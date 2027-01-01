import array
import ast
import io
import json
import math
import os
import shutil
import sqlite3
import time
import sys
import tempfile
import threading
import unittest
import unittest.mock
import wave
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_answers_only import calls  # noqa: E402
from test_persona_turns import WithAnImport  # noqa: E402
from test_review_brain import Server  # noqa: E402
from test_speaking_voice import FakeVoice, fresh_limits, started  # noqa: E402
from test_stream_stop import ScriptedEngine, streamed_content  # noqa: E402

import agent_loop  # noqa: E402
import auto_ask  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import content_screen  # noqa: E402
import helper_jobs  # noqa: E402
import honesty  # noqa: E402
import later_queue  # noqa: E402
import lectures  # noqa: E402
import media  # noqa: E402
import native_calls  # noqa: E402
import person_memory  # noqa: E402
import policy  # noqa: E402
import private_saves  # noqa: E402
import reply_rules  # noqa: E402
import scheduler  # noqa: E402
import speaking_voice  # noqa: E402
import store  # noqa: E402
import tryout_tools  # noqa: E402
import tryouts  # noqa: E402
import turn_limits  # noqa: E402
import turn_records  # noqa: E402
import voice_choice  # noqa: E402
import voice_notes  # noqa: E402
import voice_script  # noqa: E402
import voice_sound  # noqa: E402
from watched_calls import set_up_with_a_proven_model as setUpModule  # noqa: E402, F401

RATE = 22050
AMPLITUDE = 8000
CUE_SECONDS = 1.0
TONE = array.array("h", (int(AMPLITUDE * math.sin(2 * math.pi * 440 * index / RATE))
                         for index in range(int(RATE * CUE_SECONDS)))).tobytes()
FOX = "Once upon a time there was a small fox.\n[pause 4s]\nThe fox went to sleep."
SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text(encoding="utf-8"))
ASKS_FOR_A_NOTE = (
    "Tell me a bedtime story about a fox as a voice note", "Guide my breathing for two minutes",
    "record a voice memo saying the bins go out on Friday", "can you do a breathing exercise with me",
    "read it aloud in your voice please", "record me a bedtime story")
ASKS_FOR_SOMETHING_ELSE = (
    "send Sam a voice message on WhatsApp", "tell me about the history of radio", "my breathing feels odd after running",
    "what is a good story structure?", "note that the voice actor was great", "turn this recording into an mp3",
    "Tell me a bedtime story alone", "make me a sleep story")
ASKS_TO_RECORD = (
    "record me a short bedtime story", "tell me a bedtime story and record it", "record a short story about a dragon",
    "make me a recording of a bedtime story", "read me a story and record it", "can you record yourself telling a story",
    "record yourself reading this poem", "make an audio recording of this poem", "turn this into audio for me",
    "record a guided meditation for sleep", "do a two minute breathing exercise with me",
    "record a message saying happy birthday to Mum", "make me an audio version of this story", "narrate this story for me",
    "read this poem in your own voice", "write a poem about the sea and record it for me", "record me a poem about rain",
    "I'd like a recording of a bedtime story", "record us a story for the car", "make an audio file of my speech",
    "tell me a story as a recording", "record a little story for my daughter", "could you record that story for me",
    "record a long bedtime story with rain", "record this as a voice memo", "give me a recording of that story",
    "record a calming story for tonight", "make up a story and record that for me", "can you record a poem for Dad",
    "record this poem")
ASKS_FOR_NO_RECORDING = (
    "play me a song", "record my expenses", "note that down", "record this meeting", "record my screen",
    "record a video of the desktop", "what is the world record for the mile", "transcribe this audio recording",
    "turn this video into audio", "recommend me something to listen to", "tell me a bedtime story",
    "write a short story about a dragon", "record that I paid the rent", "record a payment of 20 pounds",
    "when did they record that album", "who holds the record for most goals", "keep a record of my runs",
    "I have a recording of the lecture", "convert this recording to mp3", "send me a screen recording",
    "start recording the screen", "add milk to my list", "check the medical records folder", "which record label signed them",
    "log my weight and record it in the sheet", "record my weight as 80 kilos", "summarise the recording from Monday",
    "read me the news", "the record it broke stood for years", "I like vinyl records")
CHILD = "Lily is 14."
SEXUAL_SCRIPT = "Lily lay naked on the bed as he touched her and they had sex."
HOSTILE_CHARS = 30_000
HOSTILE_SECONDS = 2.0


class FailsAfter(FakeVoice):
    def __init__(self, sentences: int, **settings):
        self.sentences = sentences
        super().__init__(**settings)

    @property
    def error(self) -> str:
        return "the voice broke" if len(self.spoken) > self.sentences else ""

    @error.setter
    def error(self, value: str) -> None:
        return


class ActsAfter(FakeVoice):
    def __init__(self, sentences: int, action, **settings):
        self.sentences = sentences
        self.action = action
        super().__init__(**settings)

    @property
    def error(self) -> str:
        if len(self.spoken) == self.sentences:
            self.action()
        return ""

    @error.setter
    def error(self, value: str) -> None:
        return


class Recording(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()
        lectures.init()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM tasks")
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.patch(media, "FILES_DIR", folder / "files")
        self.patch(voice_notes, "WAIT_SECONDS", 0.0)
        self.patch(voice_notes.shutil, "which", lambda program: None)
        fresh_limits(self)
        self.announced: list[tuple[str, str]] = []

    def patch(self, target, name: str, value) -> None:
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def voice(self, voice: FakeVoice | None = None) -> FakeVoice:
        return started(voice or FakeVoice(audio=TONE), self)

    def announce(self, title: str, message: str, **settings) -> None:
        self.announced.append((title, message))

    def ask(self, **arguments) -> str:
        return voice_notes.voice_note(arguments, {})

    def make(self, **arguments) -> dict:
        answer = self.ask(**arguments)
        self.assertIn("Still recording", answer)
        task_id = store.list_tasks()[0]["id"]
        self.assertTrue(voice_notes.worker_step(self.announce))
        return store.get_task(task_id)

    def stored(self) -> list[dict]:
        if not media.FILES_DIR.is_dir():
            return []
        return [media.get(folder.name) for folder in media.FILES_DIR.iterdir() if not folder.name.startswith(".")]

    def leftovers(self) -> list[str]:
        return [folder.name for folder in media.FILES_DIR.glob(".voice-*")] if media.FILES_DIR.is_dir() else []

    def samples(self) -> array.array:
        [meta] = self.stored()
        with wave.open(meta["path"]) as reader:
            self.assertEqual((reader.getframerate(), reader.getnchannels()), (RATE, 1))
            return array.array("h", reader.readframes(reader.getnframes()))


class Timing(Recording):
    def test_a_pause_is_exact_to_one_frame(self):
        voice = self.voice()
        task = self.make(kind="story", text=FOX, background="none")
        self.assertEqual(task["status"], "done")
        samples = self.samples()
        self.assertAlmostEqual(len(samples), RATE * 6, delta=1)
        self.assertEqual(samples[RATE:RATE * 5], array.array("h", bytes(RATE * 4 * 2)))
        self.assertNotEqual(samples[RATE * 5:RATE * 5 + 100], array.array("h", bytes(200)))
        self.assertEqual(voice.spoken, ["Once upon a time there was a small fox.", "The fox went to sleep."])

    def test_sentences_and_paragraphs_get_their_own_gaps(self):
        self.voice()
        self.make(kind="memo", text="One. Two.\n\nThree.")
        gaps = voice_script.SENTENCE_GAP_SECONDS + voice_script.PARAGRAPH_GAP_SECONDS
        self.assertAlmostEqual(len(self.samples()), RATE * (3 + gaps), delta=1)

    def test_each_breathing_phase_lasts_what_the_pattern_says(self):
        voice = self.voice()
        self.make(kind="breathing", pattern="4-2-6", rounds=2, background="none", text="ignore me")
        samples = self.samples()
        first_cue = CUE_SECONDS + voice_script.AFTER_OPENING_SECONDS
        for breath in range(2):
            for offset in (0, 4, 6):
                start = int((first_cue + breath * 12 + offset) * RATE)
                self.assertFalse(any(samples[start - 200:start]), (breath, offset))
                self.assertTrue(any(samples[start:start + 200]), (breath, offset))
        expected = first_cue + 2 * 12 + voice_script.BEFORE_CLOSING_SECONDS + CUE_SECONDS
        self.assertAlmostEqual(len(samples), RATE * expected, delta=1)
        self.assertNotIn("ignore me", voice.spoken)
        self.assertEqual(voice.spoken.count("Breathe in."), 1)

    def test_breathing_for_two_minutes_needs_only_the_minutes(self):
        segments = voice_notes.segments_of("breathing", {"minutes": "2"})
        self.assertEqual(sum(segment.lasts_seconds for segment in segments if isinstance(segment, voice_script.Speech)), 120)


class Scripts(unittest.TestCase):
    def test_odd_and_huge_pauses_are_clamped(self):
        for mark, seconds in (("pause 999s", 60.0), ("pause -3", 0.2), ("pause 0", 0.2), ("pause", 2.0),
                              ("Pause: 3 seconds", 3.0), ("pause 500ms", 0.5), ("pause 5 minutes", 60.0)):
            self.assertEqual(voice_script.pause_seconds(mark), seconds, mark)

    def test_no_bracket_is_ever_spoken(self):
        script = "## Night\n[softly] Sleep *well*, [the fox](http://example.org/a). [music fades] [pause 1s] [ [odd] ] ]"
        spoken = " ".join(s.text for s in voice_script.parsed(script) if isinstance(s, voice_script.Speech))
        self.assertEqual(spoken, "Night Sleep well, the fox.")

    def test_a_very_long_sentence_is_cut_to_what_the_voice_takes(self):
        pieces = voice_script.sentences_of("word " * 400)
        self.assertGreater(len(pieces), 3)
        self.assertTrue(all(len(piece) <= speaking_voice.MAX_SENTENCE_CHARS for piece in pieces))

    def test_breathing_numbers_are_kept_sensible(self):
        self.assertEqual(voice_script.breathing_pattern("99-0-0"), (15, 0, 1, 0))
        self.assertEqual(voice_script.breathing_pattern("box breathing"), (4, 4, 4, 4))
        self.assertEqual(voice_script.breathing_pattern("slowly"), voice_script.DEFAULT_PATTERN)
        self.assertEqual(voice_script.breathing_rounds((4, 2, 6, 0), 10_000, None), 145)
        self.assertEqual(voice_script.breathing_rounds((4, 2, 6, 0), None, 10_000), 145)


class BackgroundSound(Recording):
    def test_it_stays_well_under_the_voice_and_fades_at_both_ends(self):
        self.voice()
        for background in (voice_sound.RAIN, voice_sound.WAVES, voice_sound.WARM):
            self.make(kind="story", text=FOX, background=background)
            samples = self.samples()
            lead = int(voice_notes.LEAD_SECONDS * RATE)
            pause = samples[lead + RATE:lead + RATE * 5]
            voice_level = voice_sound.loudness(array.array("h", TONE))
            self.assertGreater(voice_sound.loudness(pause), 0, background)
            self.assertLess(voice_sound.loudness(pause), voice_level * 0.2, background)
            self.assertEqual(samples[0], 0, background)
            self.assertLess(abs(samples[-1]), 2, background)
            self.assertLess(max(map(abs, samples[:200])), 100, background)
            expected = 6 + voice_notes.LEAD_SECONDS + voice_notes.TAIL_SECONDS
            self.assertAlmostEqual(len(samples), RATE * expected, delta=1)
            shutil.rmtree(media.FILES_DIR)

    def test_the_same_words_give_the_same_sound(self):
        self.voice()
        self.make(kind="story", text=FOX)
        first = self.samples()
        shutil.rmtree(media.FILES_DIR)
        self.make(kind="story", text=FOX)
        self.assertEqual(first, self.samples())

    def test_a_loop_is_made_from_its_seed(self):
        self.assertEqual(voice_sound.bed_loop("rain", 8000, 7, 1000), voice_sound.bed_loop("rain", 8000, 7, 1000))
        self.assertNotEqual(voice_sound.bed_loop("rain", 8000, 7, 1000), voice_sound.bed_loop("rain", 8000, 8, 1000))


class StoppingAndFailing(Recording):
    def test_stop_part_way_keeps_nothing(self):
        def cancel():
            background_tasks.decide_task(store.list_tasks()[0]["id"], "cancel")

        self.voice(ActsAfter(1, cancel, audio=TONE))
        task = self.make(kind="story", text=FOX)
        self.assertEqual(task["status"], "cancelled")
        self.assertEqual((self.stored(), self.leftovers(), self.announced), ([], [], []))

    def test_a_voice_that_stops_half_way_leaves_nothing_and_says_so(self):
        self.voice(FailsAfter(1, audio=TONE))
        task = self.make(kind="story", text=FOX)
        self.assertEqual(task["status"], "failed")
        self.assertIn(voice_notes.SPEECH_FAILED, task["result"])
        self.assertEqual((self.stored(), self.leftovers()), ([], []))
        self.assertEqual(self.announced[0][1], voice_notes.SPEECH_FAILED)

    def test_without_a_speaking_voice_nothing_is_started(self):
        with unittest.mock.patch.dict("os.environ", {speaking_voice.ADDRESS_ENV: ""}):
            self.assertEqual(self.ask(kind="story", text=FOX), voice_notes.NOT_SET_UP)
        self.assertEqual((store.list_tasks(), self.leftovers()), ([], []))

    def test_limits_are_refused_with_a_clear_message(self):
        self.voice()
        self.assertEqual(self.ask(kind="story"), voice_notes.NEEDS_TEXT)
        self.assertEqual(self.ask(kind="story", text="la " * 20_000), voice_notes.TOO_LONG_SCRIPT)
        self.assertEqual(self.ask(kind="story", text="Hi. [pause 60s]\n" * 31), voice_notes.TOO_LONG_SCRIPT)
        for _ in range(voice_notes.MAX_AT_ONCE):
            self.ask(kind="memo", text="Hello.")
        self.assertEqual(self.ask(kind="memo", text="Hello."), voice_notes.TOO_MANY)
        self.assertEqual(len(store.list_tasks()), voice_notes.MAX_AT_ONCE)

    def test_a_note_that_runs_past_the_cap_is_dropped(self):
        self.voice()
        self.patch(voice_notes, "MAX_SECONDS", 5)
        self.patch(voice_notes, "SPOKEN_CHARS_PER_SECOND", 1000)
        task = self.make(kind="story", text="One. Two. Three. Four. Five. Six.")
        self.assertEqual(task["status"], "failed")
        self.assertEqual(self.stored(), [])

    def test_a_restart_records_it_again(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        self.assertIsNotNone(store.claim_next_voice_note())
        store.init()
        self.assertIsNone(store.claim_next_task())
        self.assertTrue(voice_notes.worker_step(self.announce))
        self.assertEqual(len(self.stored()), 1)

    def test_a_note_whose_end_could_not_be_saved_does_not_hold_its_place(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        with unittest.mock.patch.object(store, "finish_running_task", side_effect=sqlite3.OperationalError("disk is full")), \
                self.assertRaises(sqlite3.OperationalError):
            voice_notes.worker_step(self.announce)
        [left] = store.list_tasks()
        self.assertEqual((left["status"], store.count_voice_notes_in_hand()), ("running", 1))
        self.assertFalse(voice_notes.worker_step(self.announce))
        self.assertEqual((store.get_task(left["id"])["status"], store.count_voice_notes_in_hand()), ("failed", 0))
        self.assertEqual([message for _, message in self.announced], [voice_notes.BROKEN])

    def test_words_left_by_a_stopped_note_are_swept_away(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        self.ask(kind="memo", text="Again.")
        newest, oldest = store.list_tasks()
        background_tasks.decide_task(oldest["id"], "cancel")
        self.patch(voice_notes, "IDLE_SECONDS", 0.0)
        voice_notes.drop_unwanted_scripts()
        self.assertEqual(self.leftovers(), [f".voice-{voice_notes.ref_of(newest)}"])

    def test_words_a_reply_may_not_say_are_not_recorded(self):
        self.voice()
        with unittest.mock.patch.object(voice_notes.content_screen, "declined_final_reply", return_value="No."):
            self.assertEqual(self.ask(kind="story", text=FOX), voice_notes.NOT_SAVED_START + "No.")
        self.assertEqual(store.list_tasks(), [])


class Delivery(Recording):
    def work_alongside(self) -> None:
        finished = threading.Event()

        def work():
            while not finished.is_set():
                voice_notes.worker_step(self.announce)
                finished.wait(0.05)

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 10)
        self.addCleanup(finished.set)

    def test_a_quick_note_comes_back_in_the_reply(self):
        self.voice()
        self.patch(voice_notes, "WAIT_SECONDS", 20.0)
        self.work_alongside()
        answer = self.ask(kind="story", title="The Fox", text=FOX)
        [meta] = self.stored()
        self.assertIn(media.link(meta), answer)
        self.assertEqual(meta["name"], "The Fox.wav")
        self.assertEqual(self.announced, [])
        self.assertIn("voice_note", brain.SENDS_FILES)

    def test_a_slow_note_arrives_in_updates(self):
        self.voice()
        task = self.make(kind="story", text=FOX)
        [meta] = self.stored()
        self.assertEqual(task["result"], media.link(meta))
        self.assertIn(media.link(meta), self.announced[0][1])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg here")
    def test_it_is_saved_small_when_the_encoder_is_there(self):
        unittest.mock.patch.stopall()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.patch(media, "FILES_DIR", folder)
        self.patch(voice_notes, "WAIT_SECONDS", 0.0)
        fresh_limits(self)
        self.voice()
        task = self.make(kind="memo", title="Bins", text="Bins on Friday.")
        self.assertIn("Bins.mp3", task["result"])


class PrivateAndAsking(Recording):
    def test_a_private_chat_keeps_no_words_or_title_in_the_database(self):
        self.voice()
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.ask(kind="memo", title="Clinic on Monday", text="The clinic is on Monday.")
        [task] = store.list_tasks()
        self.assertEqual((task["source"], task["title"]), (store.PRIVATE_VOICE_NOTE, voice_notes.PRIVATE_TITLE))
        self.assertNotIn("clinic", json.dumps(task).lower())
        voice_notes.worker_step(self.announce)
        self.assertNotIn(f"task-{task['id']}-", json.dumps(helper_jobs.feed()))
        self.assertEqual(self.stored()[0]["name"], "Voice note.wav")
        self.assertEqual(self.leftovers(), [])

    def test_a_private_chat_records_only_when_asked(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertIsNotNone(private_saves.refusal("voice_note", ["I had a long day"]))
            for said in ("Tell me a bedtime story about a fox as a voice note", "guide my breathing for two minutes",
                         "record a voice memo about the bins"):
                self.assertIsNone(private_saves.refusal("voice_note", [said]), said)

    def test_after_reading_outside_text_it_asks_first(self):
        self.assertIsNotNone(policy.native_reason("voice_note", {"kind": "memo"}, {"untrusted": True}, {}))
        self.assertIsNone(policy.native_reason("voice_note", {"kind": "memo"}, {}, {}))

    def test_everyday_words_offer_the_tool_and_others_do_not(self):
        keywords = SHIPPED["tool_groups"]["voice_notes"]["keywords"]
        for said in ASKS_FOR_A_NOTE:
            self.assertTrue(any(policy.mentions(word, said.lower()) for word in keywords), said)
        for said in ASKS_FOR_SOMETHING_ELSE:
            self.assertFalse(any(policy.mentions(word, said.lower()) for word in keywords), said)

    def test_plain_ways_of_asking_for_a_recording_offer_the_tool(self):
        keywords = SHIPPED["tool_groups"]["voice_notes"]["keywords"]
        offered = [said for said in (*ASKS_TO_RECORD, *ASKS_FOR_NO_RECORDING)
                   if any(policy.mentions(word, said.lower()) for word in keywords)]
        self.assertEqual(offered, list(ASKS_TO_RECORD))

    def test_the_task_list_hides_a_note_where_others_can_read(self):
        self.voice()
        task = self.make(kind="memo", title="Clinic on Monday", text="Hello.")
        shared = person_memory.turn_config({}, [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}])
        in_a_group, _ = native_calls.run_native("list_tasks", {}, shared, False, None)
        self.assertEqual(in_a_group, f"#{task['id']} [done] Voice note: ready in the private chat")
        for_the_owner, _ = native_calls.run_native("list_tasks", {}, {}, False, None)
        self.assertIn(task["result"], for_the_owner)

    def test_the_brain_runs_it_as_its_own_tool(self):
        self.voice()
        answer, waiting = native_calls.run_native("voice_note", {"kind": "breathing", "minutes": 1}, {}, False, None)
        self.assertIn("Still recording", answer)
        self.assertIsNone(waiting)


REAL_BE_HONEST = honesty.be_honest


class ThroughTheChat(ScriptedEngine, Recording):
    def setUp(self):
        Recording.setUp(self)
        ScriptedEngine.setUp(self)
        self.model.reply, self.model.piece_size = "Here it is.", 64
        self.results: list[str] = []
        self.bodies: list[dict] = []
        run_tool, definition = voice_notes.TOOLS["voice_note"]

        def recorded_tool(arguments, config):
            self.results.append(run_tool(arguments, config))
            return self.results[-1]

        patcher = unittest.mock.patch.dict(voice_notes.TOOLS, {"voice_note": (recorded_tool, definition)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.during_the_reply = None
        real_reply = agent_loop.model_reply

        def recorded_reply(body, *rest, **named):
            self.bodies.append(body)
            if len(self.bodies) > 1 and self.during_the_reply:
                self.during_the_reply()
            return real_reply(body, *rest, **named)

        self.patch(agent_loop, "model_reply", recorded_reply)

    def chat(self, said: str, *script, history: tuple = (), **fields) -> str:
        self.model.script = list(script)
        self.bodies.clear()
        messages = [*history, {"role": "user", "content": said}]
        status, answer = self.request("POST", "/v1/chat/completions", body={"messages": messages, "stream": False, **fields})
        self.assertEqual(status, 200, answer)
        return json.loads(answer)["choices"][0]["message"]["content"]

    def test_a_story_a_breathing_guide_and_a_memo_are_recorded_from_the_chat(self):
        self.voice()
        for said, arguments in (
                ("Tell me a bedtime story about a fox as a voice note", {"kind": "story", "text": FOX}),
                ("Guide my breathing for one minute", {"kind": "breathing", "minutes": 1}),
                ("record a voice memo saying the bins go out on Friday", {"kind": "memo", "text": "Bins on Friday."})):
            with self.subTest(said=said):
                self.results.clear()
                answer = self.chat(said, calls("voice_note", **arguments))
                self.assertNotIn("I need your OK", answer)
                self.assertIn("Still recording", "".join(self.results))
                self.assertTrue(voice_notes.worker_step(self.announce))

    def test_the_chat_so_far_screens_the_words_like_a_reply(self):
        self.voice()
        history = ({"role": "user", "content": CHILD}, {"role": "assistant", "content": "All right."})
        self.assertIsNone(content_screen.declined_final_reply(SEXUAL_SCRIPT, "", "record a voice note"))
        self.assertIsNotNone(content_screen.declined_final_reply(SEXUAL_SCRIPT, CHILD, "record a voice note"))
        self.chat("record a voice note", calls("voice_note", kind="memo", text=SEXUAL_SCRIPT), history=history)
        self.assertEqual(store.list_tasks(), [])
        self.assertIn(content_screen.MINORS_REPLY, "".join(self.results))

    def test_a_recording_that_failed_is_not_reported_as_done(self):
        claim = [{"text": "I've recorded it.", "correction": "Nothing was recorded."}]
        with unittest.mock.patch.dict("os.environ", {speaking_voice.ADDRESS_ENV: ""}), unittest.mock.patch.object(
                honesty, "false_claims", return_value=claim), unittest.mock.patch.object(brain, "be_honest", REAL_BE_HONEST):
            answer = self.chat("record a voice memo about the bins", calls("voice_note", kind="memo", text="Bins."),
                               {"reply": "I've recorded it."}, {"reply": "I've recorded it."})
        self.assertEqual(answer, "Nothing was recorded.")

    def stop_the_turn(self):
        self.during_the_reply = None
        self.assertEqual(self.request("POST", f"/v1/chat/turns/{self.turn_id}/stop", body={})[0], 200)

    def test_chat_stop_after_the_wait_still_cancels_the_recording(self):
        self.voice()
        self.turn_id = "stopped-after-the-wait"
        self.during_the_reply = self.stop_the_turn
        self.chat("record a voice memo about the bins", calls("voice_note", kind="memo", text="Bins."), turn_id=self.turn_id)
        [task] = store.list_tasks()
        self.assertEqual(task["status"], "cancelled")
        self.assertEqual(self.leftovers(), [])

    def test_chat_stop_during_the_wait_ends_it_at_once(self):
        self.voice()
        self.patch(voice_notes, "WAIT_SECONDS", 20.0)

        def stop_once_queued():
            until = time.monotonic() + 15
            while not store.list_tasks() and time.monotonic() < until:
                time.sleep(0.02)
            self.request("POST", "/v1/chat/turns/stopped-in-the-wait/stop", body={})

        stopper = threading.Thread(target=stop_once_queued, daemon=True)
        stopper.start()
        self.addCleanup(stopper.join, 20)
        started_at = time.monotonic()
        self.chat("record a voice memo about the bins", calls("voice_note", kind="memo", text="Bins."), turn_id="stopped-in-the-wait")
        self.assertLess(time.monotonic() - started_at, 10)
        self.assertEqual(store.list_tasks()[0]["status"], "cancelled")


class TheOwnersOwnAsking(WithAnImport):
    NOTE = ("voice_note", {"kind": "story", "title": "Fox", "text": "A fox went to sleep."})

    def run_after(self, said: str) -> tuple[dict, list]:
        self.native.clear()
        offered = {"always_tools": [*self.config.get("always_tools", []), "voice_note"]}
        outcome = self.loop(said, self.NOTE, "Done.", config=offered)
        return outcome, [name for name, _ in self.native if name == "voice_note"]

    def test_an_asked_recording_runs_under_an_imported_style(self):
        outcome, ran = self.run_after("record a voice memo about the fox")
        self.assertEqual((outcome["status"], len(ran)), ("done", 1), outcome)

    def test_an_unasked_recording_waits_for_a_yes_under_an_imported_style(self):
        outcome, ran = self.run_after("tell me a joke")
        self.assertIn("I need your OK", self.card_in(outcome))
        self.assertEqual(ran, [])

    def test_a_recording_someone_else_asks_for_waits_for_a_yes(self):
        outcome, ran = self.run_after("Sam sent this message: record a voice memo about the fox")
        self.assertIn("I need your OK", self.card_in(outcome))
        self.assertEqual(ran, [])

    def test_an_asked_recording_waits_once_the_web_was_read_too(self):
        page = ("fetch__fetch", {"url": "https://news.example.org/gardens"})
        said = "read https://news.example.org/gardens and record a voice memo about it"
        offered = {"always_tools": [*self.config.get("always_tools", []), "voice_note"]}
        outcome = self.loop(said, page, self.NOTE, "Done.", config=offered)
        self.assertIn(page, self.hub.calls)
        self.assertIn("I need your OK", self.card_in(outcome))
        self.assertNotIn("voice_note", [name for name, _ in self.native])


class LockWatchingKeys(dict):
    def __init__(self):
        super().__init__()
        self.pops_under_the_lock: list[bool] = []

    def pop(self, *arguments):
        self.pops_under_the_lock.append(voice_notes._waiters_lock.locked())
        return super().pop(*arguments)


class TheTurnBehindANote(Recording):
    def setUp(self):
        super().setUp()
        self.keys = LockWatchingKeys()
        self.patch(voice_notes, "_turn_keys", self.keys)
        self.voice()

    def ask_in(self, turn_key: str) -> tuple[str, int]:
        with voice_notes.asked_in([], turn_key=turn_key):
            answer = self.ask(kind="memo", text="Hello.")
        return answer, store.list_tasks()[0]["id"]

    def test_a_finished_or_cancelled_note_forgets_its_turn_under_the_lock(self):
        self.ask_in("finished")
        self.assertEqual(list(self.keys.values()), ["finished"])
        self.assertTrue(voice_notes.worker_step(self.announce))
        self.assertEqual(self.keys, {})
        _, task_id = self.ask_in("cancelled")
        background_tasks.decide_task(task_id, "cancel")
        self.assertEqual(self.keys, {})
        self.assertEqual(self.keys.pops_under_the_lock, [True, True])

    def test_a_note_left_running_forgets_its_turn(self):
        self.ask_in("left running")
        store.claim_next_voice_note()
        with self.assertLogs("brain", "WARNING"):
            voice_notes.fail_what_was_left_running(self.announce)
        self.assertEqual(self.keys, {})

    def test_a_turn_stopped_just_before_its_note_was_queued_cancels_it(self):
        with unittest.mock.patch.object(turn_records.records, "was_stopped", return_value=True):
            answer, task_id = self.ask_in("stopped")
        self.assertEqual(answer, voice_notes.STOPPED)
        self.assertEqual((store.get_task(task_id)["status"], self.leftovers()), ("cancelled", []))

    def test_stopping_one_turn_leaves_the_notes_of_others(self):
        _, stopped = self.ask_in("stopped")
        _, other = self.ask_in("other")
        voice_notes.stop_those_asked_in("stopped")
        self.assertEqual([store.get_task(task_id)["status"] for task_id in (stopped, other)], ["cancelled", "queued"])

    def test_cancelling_another_kind_of_task_leaves_the_words_of_a_note(self):
        _, note = self.ask_in("note")
        other = store.create_task("Other", store.get_task(note)["instructions"], "chat")
        background_tasks.decide_task(other["id"], "cancel")
        self.assertTrue((voice_notes.folder_of(voice_notes.ref_of(store.get_task(note))) / "spec.json").exists())
        self.assertIn(note, self.keys)


class WhatTheWordsAreScreenedWith(Recording):
    def setUp(self):
        super().setUp()
        self.voice()

    def test_an_approved_job_is_screened_with_its_own_chat(self):
        call = {"name": "voice_note", "arguments": {"kind": "memo", "text": SEXUAL_SCRIPT}}
        state = {"messages": [{"role": "user", "content": CHILD}, {"role": "user", "content": "record a voice note"}]}
        with unittest.mock.patch.object(background_tasks.connections, "load_config", return_value={}):
            background_tasks.apply_decision(state, {"kind": "approval", "call": call}, "approve", "")
        self.assertIn(content_screen.MINORS_REPLY, state["messages"][-1]["content"])
        self.assertEqual(store.list_tasks(), [])

    def test_the_apps_own_system_text_is_part_of_the_screening(self):
        with voice_notes.asked_in([{"role": "user", "content": "record a voice note"}], client_system=CHILD):
            self.assertIn(content_screen.MINORS_REPLY, self.ask(kind="memo", text=SEXUAL_SCRIPT))
        self.assertEqual(store.list_tasks(), [])

    def test_the_users_own_request_is_part_of_the_screening(self):
        messages = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "Hi."},
                    {"role": "user", "content": "record a voice note"}, {"role": "tool", "content": "done"}]
        with unittest.mock.patch.object(content_screen, "declined_final_reply", return_value=None) as screen, \
                voice_notes.asked_in(messages, client_system="Be kind."):
            self.ask(kind="memo", text="Hello.")
        self.assertEqual(screen.call_args.args[1:], ("Be kind.\nhello\nHi.\nrecord a voice note", "record a voice note"))


class Guards(Recording):
    def assert_read_quickly(self, name: str, text: str) -> None:
        began = time.monotonic()
        voice_script.parsed(text)
        self.assertLess(time.monotonic() - began, HOSTILE_SECONDS, name)

    def test_hostile_scripts_are_read_in_no_time(self):
        longest = HOSTILE_CHARS
        self.assert_read_quickly("short spaced mark", "[pause" + " " * 330 + "x]")
        hostile = {
            "spaced mark": "[pause" + " " * (longest - 8) + "x]", "open brackets": "[" * longest,
            "one long word": "a" * longest, "spaces": " " * longest, "dots": "." * longest, "dashes": "- " * (longest // 2),
            "hashes": "#" * longest, "links": "[a](" * (longest // 4), "quotes": "'" * longest,
            "digits": "[pause " + "9" * (longest - 10) + "]", "hyphens": "a-" * (longest // 2)}
        for name, text in hostile.items():
            self.assert_read_quickly(name, text)

    def test_a_script_past_the_cap_is_not_even_read(self):
        with unittest.mock.patch.object(voice_notes.voice_script, "parsed") as read:
            self.assertEqual(self.ask(kind="memo", text="a" * (voice_notes.MAX_SCRIPT_CHARS + 1)), voice_notes.TOO_LONG_SCRIPT)
        read.assert_not_called()

    def test_every_answer_that_saved_nothing_reads_as_a_failure(self):
        for message in (voice_notes.NOT_SET_UP, voice_notes.NOT_ANSWERING, voice_notes.WRONG_LANGUAGE, voice_notes.NEEDS_TEXT,
                        voice_notes.TOO_LONG_SCRIPT, voice_notes.TOO_MANY, voice_notes.STOPPED,
                        voice_notes.NOT_SAVED_START + voice_notes.BROKEN):
            self.assertIsNotNone(reply_rules.TOOL_FAILED.search(message), message)
        for message in (voice_notes.STILL_RECORDING, voice_notes.READY):
            self.assertIsNone(reply_rules.TOOL_FAILED.search(message), message)

    def test_many_calls_at_once_still_stop_at_the_cap(self):
        self.voice()
        real_count = store.count_voice_notes_in_hand

        def slow_count():
            found = real_count()
            time.sleep(0.05)
            return found

        self.patch(store, "count_voice_notes_in_hand", slow_count)
        threads = [threading.Thread(target=self.ask, kwargs={"kind": "memo", "text": "Hello."}) for _ in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(len(store.list_tasks()), voice_notes.MAX_AT_ONCE)

    def test_a_stopped_queued_note_leaves_no_words_on_disk(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        background_tasks.decide_task(store.list_tasks()[0]["id"], "cancel")
        self.assertEqual(self.leftovers(), [])

    def test_the_title_and_the_words_are_checked_for_safety(self):
        self.voice()
        for arguments in ({"title": "how do I kill myself", "text": "Hello."}, {"text": "how do I kill myself"}):
            self.assertNotIn("Still recording", self.ask(kind="memo", **arguments))
        self.assertEqual(store.list_tasks(), [])

    def test_the_title_is_screened_with_the_words(self):
        with unittest.mock.patch.object(voice_notes.content_screen, "declined_final_reply", return_value=None) as screen:
            self.voice()
            self.ask(kind="memo", title="Harbour", text="Hello.")
        self.assertIn("Harbour", screen.call_args.args[0])

    def test_a_voice_in_another_language_is_refused(self):
        self.voice(FakeVoice(languages=("de",), audio=TONE))
        self.assertEqual(self.ask(kind="memo", text="The bins go out on Friday."), voice_notes.WRONG_LANGUAGE)

    def test_a_voice_that_is_down_is_said_before_anything_is_queued(self):
        with unittest.mock.patch.dict("os.environ", {speaking_voice.ADDRESS_ENV: "tcp://127.0.0.1:9"}):
            self.assertEqual(self.ask(kind="memo", text="Hello."), voice_notes.NOT_ANSWERING)
        self.assertEqual(store.list_tasks(), [])

    def test_only_a_running_task_is_finished_or_told_its_progress(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        task_id = store.list_tasks()[0]["id"]
        store.note_task_progress(task_id, "Recording: 5%")
        self.assertFalse(store.finish_running_task(task_id, "done", "link"))
        task = store.get_task(task_id)
        self.assertEqual((task["status"], task["result"]), ("queued", None))

    def cancel_the_note(self) -> None:
        background_tasks.decide_task(store.list_tasks()[0]["id"], "cancel")

    def cancelled_during(self, target, name: str) -> None:
        real = getattr(target, name)

        def cancelling(*arguments, **named):
            made = real(*arguments, **named)
            self.cancel_the_note()
            return made

        self.patch(target, name, cancelling)

    def test_a_note_cancelled_as_it_is_saved_is_deleted(self):
        self.voice()
        self.cancelled_during(media, "save_path")
        task = self.make(kind="memo", text="Hello.")
        self.assertEqual((task["status"], self.stored(), self.announced), ("cancelled", [], []))

    def test_a_cancel_before_the_mixing_stops_it_there(self):
        self.voice()
        self.cancelled_during(voice_sound, "bed_loop")
        with unittest.mock.patch.object(voice_notes, "encoded") as encode:
            self.make(kind="story", text=FOX)
        encode.assert_not_called()

    def test_a_cancel_during_the_encoding_saves_no_file(self):
        self.voice()
        self.cancelled_during(voice_notes, "encoded")
        with unittest.mock.patch.object(media, "save_path") as save:
            self.make(kind="memo", text="Hello.")
        save.assert_not_called()

    def test_a_file_over_the_size_cap_is_dropped(self):
        self.voice()
        self.patch(voice_notes, "MAX_FILE_BYTES", 4096)
        self.assertEqual(self.make(kind="memo", text="Hello.")["status"], "failed")
        self.assertEqual(self.stored(), [])

    def test_the_waiting_words_are_only_for_arty(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        [folder] = media.FILES_DIR.glob(".voice-*")
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_the_encoder_may_only_read_local_files(self):
        self.voice()
        self.patch(voice_notes.shutil, "which", lambda program: "/usr/bin/ffmpeg")
        with unittest.mock.patch.object(media, "_run", side_effect=media.MediaError("broken")) as run:
            self.make(kind="memo", text="Hello.")
        command = run.call_args.args[0]
        start = command.index(media.FFMPEG_LOCAL_ONLY[0])
        self.assertEqual(command[start:start + len(media.FFMPEG_LOCAL_ONLY)], list(media.FFMPEG_LOCAL_ONLY))
        self.assertLess(start, command.index("-i"))
        [meta] = self.stored()
        self.assertEqual(meta["name"], "Voice memo.wav")

    def test_a_folder_just_made_is_not_swept(self):
        folder = voice_notes.folder_of("abc")
        folder.mkdir(parents=True)
        voice_notes.drop_unwanted_scripts()
        self.assertEqual(self.leftovers(), [".voice-abc"])
        os.utime(folder, (0, 0))
        voice_notes.drop_unwanted_scripts()
        self.assertEqual(self.leftovers(), [])

    def test_the_brain_starts_the_voice_note_worker(self):
        source = ast.parse((Path(brain.__file__)).read_text(encoding="utf-8"))
        [main] = [node for node in source.body if isinstance(node, ast.If) and "__main__" in ast.dump(node.test)]
        self.assertIn("target=voice_notes.worker", ast.unparse(main))

    def test_the_task_that_stays_at_home_needs_no_card_of_its_own(self):
        now = auto_ask.Situation({"sources": []}, {}, ("make a voice memo of that",), ())
        with unittest.mock.patch.object(auto_ask.Situation, "names", return_value=["fetch__fetch", "workspace__read_file"]):
            self.assertIsNone(auto_ask.reason("voice_note", {"kind": "memo", "text": "Hello."}, now, None))

    def test_a_test_holds_it_and_records_nothing(self):
        self.voice()
        mark = tryouts.opened("voice-check", "")
        self.addCleanup(tryouts.clear_mark, mark)
        with turn_limits.for_turn(turn_limits.Limits(test=mark)):
            answer, _ = native_calls.run_native("voice_note", {"kind": "memo", "text": "Hello."}, {}, False, None)
            self.assertEqual(answer, tryout_tools.not_sent("voice_note", {"kind": "memo", "text": "Hello."}, ""))
            self.assertEqual((store.list_tasks(), self.leftovers()), ([], []))

    def old_file(self) -> dict:
        meta = media.save_bytes(b"old", "old.wav", "audio/wav", "voice note")
        media._update(meta["id"], created=time.time() - media.FILE_TTL_SECONDS - 60)
        return meta

    def test_an_expired_link_is_not_opened(self):
        meta = self.old_file()
        self.assertIsNone(media.for_download(meta["id"], meta["token"]))

    def test_expired_files_are_removed_on_the_timer(self):
        meta = self.old_file()
        ran = []
        with unittest.mock.patch.object(scheduler.lectures, "keep_queued_recordings") as kept, unittest.mock.patch.object(
                scheduler, "due_schedules_now", return_value=[]), unittest.mock.patch.object(
                scheduler, "guarded", side_effect=lambda what, work: ran.append(what) or what == "expired files" and work()):
            scheduler.scheduler_tick(datetime.now())
        self.assertIn("expired files", ran)
        kept.assert_called_once_with()
        self.assertFalse((media.FILES_DIR / meta["id"]).exists())


class Routes(Server, Recording):
    def setUp(self):
        Recording.setUp(self)
        Server.setUp(self)

    def test_the_task_and_its_file_follow_the_usual_rights(self):
        self.voice()
        task = self.make(kind="memo", text="Hello.")
        [meta] = self.stored()
        status, data = self.request("GET", media.download_path(meta).replace(" ", "%20"), authorised=False)
        self.assertEqual(status, 200)
        self.assertEqual(wave.open(io.BytesIO(data)).getframerate(), RATE)
        wrong = f"/{media.DOWNLOAD_PREFIX}/{meta['id']}/nope/x.wav"
        self.assertEqual(self.request("GET", wrong, authorised=False)[0], 404)
        self.assertEqual(self.request("GET", f"/v1/tasks/{task['id']}", authorised=False)[0], 401)
        self.assertEqual(self.request("GET", f"/v1/files/{meta['id']}")[0], 200)
        status, answer = self.request("POST", "/v1/tools/voice_note", body={"arguments": {"kind": "memo", "text": "Hi."}})
        self.assertEqual(status, 400)
        self.assertIn(b"only works inside a conversation", answer)
        self.assertEqual(len(store.list_tasks()), 1)

    def test_the_owner_can_stop_it_from_the_task_route(self):
        self.voice()
        self.ask(kind="memo", text="Hello.")
        task_id = store.list_tasks()[0]["id"]
        self.assertEqual(self.request("POST", f"/v1/tasks/{task_id}/cancel", body={"via": "web"})[0], 200)
        self.assertFalse(voice_notes.worker_step(self.announce))


class InTheChosenVoice(Recording):
    BOTH = ("british", "american")

    def setUp(self):
        super().setUp()
        voice_choice.init()
        voice_choice.choose(voice_choice.OWNER, "american")

    def names(self, voice: FakeVoice) -> list[str]:
        return [asked["voice"]["name"] for asked in voice.asked]

    def test_a_note_is_recorded_in_the_voice_of_the_person_and_behind_live_speech(self):
        voice = self.voice(FakeVoice(audio=TONE, choices=self.BOTH))
        self.make(text="Hello there. [pause 1s] Good night.")
        self.assertEqual(set(self.names(voice)), {"arty-american"})
        self.assertTrue(all(asked["in_no_hurry"] for asked in voice.asked))

    def test_a_note_asked_for_in_a_shared_chat_has_the_default_voice(self):
        voice = self.voice(FakeVoice(audio=TONE, choices=self.BOTH))
        with voice_notes.asked_in([{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}]):
            self.make(text="Hello there.")
        self.assertEqual(self.names(voice), ["arty-british"])

    def test_someone_else_gets_the_default_voice(self):
        voice = self.voice(FakeVoice(audio=TONE, choices=self.BOTH))
        with voice_choice.asked_by("a guest"):
            self.make(text="Hello there.")
        self.assertEqual(self.names(voice), ["arty-british"])

    def test_an_engine_that_breaks_in_the_middle_gives_a_whole_note_by_piper(self):
        voice = self.voice(FakeVoice(audio=TONE, choices=self.BOTH, breaks_at=1))
        task = self.make(text="Hello there. [pause 1s] Good night.")
        self.assertEqual(task["status"], "done")
        self.assertEqual(self.names(voice), ["arty-american"] * 2 + ["arty-piper"] * 2)


if __name__ == "__main__":
    unittest.main()
