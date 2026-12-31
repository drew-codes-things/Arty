import contextlib
import hashlib
import io
import json
import random
import re
import sys
import tempfile
import types
import unittest
import unittest.mock
import wave
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import voice_rubric  # noqa: E402
import voice_scores  # noqa: E402
from voice_scores import StandInVoice  # noqa: E402

GOOD = StandInVoice()
FEW_SENTENCES = {label: voice_scores.SENTENCES[label] for label in ("number", "list", "short", "bad news")}
USUAL_SENTENCES = voice_scores.SENTENCES
ALL_SENTENCES = voice_scores.SENTENCES | voice_scores.MORE_SENTENCES
USUAL_SENTENCES_SHA256 = "51e8157cf9510c0e0e1792438338e734e6caf13dd04e06c675aa4496cf6697bc"
LONG_SENTENCE = voice_scores.SENTENCES["long"]
THREE_MARKS = "Bring the small lamp, the long rope and a map. Then wait here, please."


def sentence_with(words=100.0, label="", **scores):
    parts = {part.name: {"value": 1.0, "score": 100.0} for part in voice_rubric.PARTS}
    parts |= {name: {"value": score, "score": score} for name, score in {"words": words, **scores}.items()}
    return {"sentence": label, "text": label, "error": "", "parts": parts}


def result_of(voice, sentences):
    return {"voice": voice, "sentences": [{**sentence, "sentence": str(number), "text": str(number)} for number, sentence in enumerate(sentences)]}


def last_row(table):
    return next(line for line in table.splitlines() if line.startswith("| all |"))


def sound_of(voice, said=THREE_MARKS):
    return voice_rubric.read_sound(voice.wav(said))


def scores(voice, said=THREE_MARKS, heard=None, making_seconds=0.1):
    parts = voice_rubric.score_sound(sound_of(voice, said), said, heard, making_seconds)
    return {name: part["score"] for name, part in parts.items()}


class SilentVoice:
    def wav(self, text):
        return StandInVoice(volume=0.0).wav(text)


class ClickingVoice:
    def wav(self, text):
        sound = sound_of(StandInVoice(volume=0.002), text)
        sound.samples[len(sound.samples) // 2] = 32767
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(sound.rate)
            writer.writeframes(sound.samples.tobytes())
        return buffer.getvalue()


class BrokenVoice:
    def wav(self, text):
        if text != voice_scores.WARM_UP:
            raise RuntimeError("the model fell over")
        return GOOD.wav(text)


class StereoVoice:
    def wav(self, text):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(2)
            writer.setsampwidth(2)
            writer.setframerate(16000)
            writer.writeframes(bytes(64000))
        return buffer.getvalue()


class TheRubric(unittest.TestCase):
    def test_the_parts_add_up_to_a_hundred(self):
        self.assertEqual(sum(part.weight for part in voice_rubric.PARTS), 100)

    def test_each_part_counts_for_its_weight(self):
        weights = {"words": 30, "pace": 10, "pauses": 15, "clipping": 10, "silence": 10, "loudness": 10, "pitch": 5, "first sound": 10}
        nothing = dict.fromkeys(weights, 0.0)
        self.assertEqual({name: voice_rubric.total({**nothing, name: 100.0}) for name in weights}, weights)

    def score_with(self, part, pace=150, before=0.0, after=0.0, making_seconds=0.0, **measured):
        start = round(100 * before)
        end = start + round(100 * 60 * 10 / pace)
        sound = types.SimpleNamespace(speech_start=start, speech_end=end, levels=range(end + round(100 * after)))
        found = {"is_cut_off": False, "pauses_share": None, "clipped_percent": 0.0, "loudness": -20.0, "pitch_range": 8.0, **measured}
        with unittest.mock.patch.multiple(voice_rubric, **{name: unittest.mock.Mock(return_value=value) for name, value in found.items()}):
            parts = voice_rubric.score_sound(sound, "one two three four five six seven eight nine ten", None, making_seconds)
        return parts[part]["score"]

    def test_the_limits_of_each_part(self):
        limits = {
            ("pace", "pace"): {90: 0, 110: 50, 130: 100, 190: 100, 220: 50, 250: 0},
            ("clipping", "clipped_percent"): {0.0: 100, 0.05: 50, 0.1: 0},
            ("silence", "before"): {0.25: 100, 0.4: 80, 1.0: 0},
            ("silence", "after"): {0.6: 100, 1.3: 50, 2.0: 0},
            ("loudness", "loudness"): {-40: 0, -33: 50, -26: 100, -14: 100, -10: 50, -6: 0},
            ("pitch", "pitch_range"): {1: 0, 2.5: 50, 4: 100, 14: 100, 19: 50, 24: 0},
            ("first sound", "making_seconds"): {0.5: 100, 1.25: 50, 2.0: 0},
        }
        for (part, setting), scores_at in limits.items():
            for value, score in scores_at.items():
                with self.subTest(part=part, setting=setting, value=value):
                    self.assertAlmostEqual(self.score_with(part, **{setting: value}), score, delta=0.7)

    def test_the_limits_of_a_pause(self):
        limits = {",": {50: 0, 85: 50, 120: 100, 700: 100, 1100: 50, 1500: 0}, ".": {100: 0, 175: 50, 250: 100, 1000: 100, 1500: 50, 2000: 0}}
        for mark, credit_at in limits.items():
            for milliseconds, credit in credit_at.items():
                with self.subTest(mark=mark, milliseconds=milliseconds):
                    self.assertAlmostEqual(100 * voice_rubric.pause_credit(mark, milliseconds), credit)

    def test_only_three_samples_in_a_row_at_full_scale_are_clipped(self):
        for run, percent in ((1, 0.0), (2, 0.0), (3, 30.0)):
            for peak in (32767, -32768):
                with self.subTest(run=run, peak=peak):
                    sound = voice_rubric.Sound(array("h", [peak] * run + [0] * (10 - run)), 8000)
                    self.assertAlmostEqual(voice_rubric.clipped_percent(sound), percent)

    def test_a_good_voice_has_full_marks(self):
        self.assertEqual({name: score for name, score in scores(GOOD, heard=THREE_MARKS).items() if score != 100.0}, {})

    def test_each_fault_costs_its_own_part(self):
        faults = {
            "pace": (StandInVoice(letter_seconds=0.03), StandInVoice(letter_seconds=0.2, comma_gap=0.6, stop_gap=0.9)),
            "pauses": (StandInVoice(comma_gap=0.03, stop_gap=0.03), StandInVoice(comma_gap=1.6, stop_gap=2.1)),
            "clipping": (StandInVoice(volume=1.0),),
            "silence": (StandInVoice(lead=1.1), StandInVoice(tail=2.1), StandInVoice(lead=0.0), StandInVoice(tail=0.0)),
            "loudness": (StandInVoice(volume=0.005),),
            "pitch": (StandInVoice(swing=0.0),),
        }
        for part, voices in faults.items():
            for voice in voices:
                with self.subTest(part=part, voice=voice):
                    self.assertEqual(scores(voice)[part], 0.0)

    def test_pauses_only_count_at_the_marks(self):
        elsewhere = "Bring, the small lamp the long rope and a map Then wait here please."
        self.assertEqual(voice_rubric.pauses_share(sound_of(GOOD, elsewhere), THREE_MARKS), 0.0)

    def test_a_short_pause_at_a_full_stop_is_half_a_fault(self):
        hurried = scores(StandInVoice(stop_gap=0.12))["pauses"]
        self.assertGreater(hurried, 60)
        self.assertLess(hurried, 80)

    def test_a_short_form_is_no_full_stop(self):
        self.assertEqual(voice_rubric.marks_in("Ask Dr. Patel today."), [])

    def test_the_first_sound_counts_the_making_and_the_silence(self):
        found = voice_rubric.score_sound(sound_of(StandInVoice(lead=0.5)), THREE_MARKS, None, 0.75)["first sound"]
        self.assertEqual(found, {"value": 1.25, "score": 50.0})

    def test_pitch_range_is_measured_in_semitones(self):
        self.assertAlmostEqual(voice_rubric.pitch_range(sound_of(StandInVoice(swing=0.25))), 8.4, delta=1.0)

    def test_what_a_short_sentence_cannot_show_is_not_scored(self):
        found = scores(GOOD, "All done.")
        self.assertEqual([name for name, score in found.items() if score is None], ["words", "pace", "pauses", "pitch"])


class TheWords(unittest.TestCase):
    def test_figures_and_words_are_the_same_words(self):
        for written, spoken in (("3,450 steps", "three thousand four hundred and fifty steps"), ("\u00a323.40", "twenty three pounds forty"),
                                ("12 January 2027", "the twelfth of January twenty twenty-seven"), ("8:15", "eight fifteen"),
                                ("1.5 kg", "one point five kilograms"), ("5 km", "five kilometers"), ("18\u00b0C", "18 degrees Celsius"),
                                ("Dr. Patel", "doctor Patel"), ("help@example.com", "help at example dot com"), ("the 30th", "the thirtieth")):
            with self.subTest(written=written):
                self.assertEqual(voice_rubric.words_of(written), voice_rubric.words_of(spoken))

    def test_other_figures_are_other_words(self):
        self.assertNotEqual(voice_rubric.words_of("48"), voice_rubric.words_of("84"))

    def test_an_and_between_things_is_kept(self):
        self.assertIn("and", voice_rubric.words_of("butter and a lemon"))

    def test_every_wrong_missing_and_extra_word_counts(self):
        said = "the code word is marmalade"
        for heard, share in ((said, 1.0), ("the code word is lemonade", 0.8), ("the code word", 0.6), ("oh the code word is marmalade", 0.8),
                             ("the code word is is marmalade", 0.8), ("the code word is marmalade if you please", 0.4), ("", 0.0)):
            with self.subTest(heard=heard):
                self.assertAlmostEqual(voice_rubric.understood_share(said, heard), share)


class TheRanking(unittest.TestCase):
    better = result_of("better", [sentence_with(90.0)] * 10 + [sentence_with(50.0)] * 4)

    def test_a_worse_voice_does_not_win_by_sentences_the_recogniser_crashed_on(self):
        worse = result_of("worse", [sentence_with(80.0)] * 10 + [sentence_with(None)] * 4)
        found = voice_scores.table([self.better, worse])
        self.assertIn("| words | 30 | 90 | 80 |", found)
        self.assertEqual(last_row(found), "| all | 100 | 97 | 94 |")
        self.assertIn("words: scored on the 10 of 14 sentences where every voice has a score", found)

    def test_too_few_shared_sentences_give_no_ranking(self):
        worse = result_of("worse", [sentence_with(80.0)] * 9 + [sentence_with(None)] * 5)
        found = voice_scores.table([self.better, worse])
        self.assertEqual(last_row(found), "| all | 100 | not ranked | not ranked |")
        self.assertIn("words: scored on the 9 of 14 sentences", found)
        self.assertIn("No ranking", found)

    def test_a_voice_that_fails_keeps_its_zeros_in_the_ranking(self):
        failed = {"sentence": "", "text": "", "error": "fell over", "parts": voice_rubric.failed_parts(True)}
        whole = result_of("whole", [sentence_with(pauses=None)] * 14)
        broken = result_of("broken", [sentence_with(pauses=None)] * 7 + [failed] * 7)
        self.assertEqual(last_row(voice_scores.table([whole, broken])), "| all | 100 | 100 | 50 |")

    def test_a_recogniser_that_crashed_on_a_voice_costs_it_the_sentence_in_the_ranking(self):
        steady = result_of("steady", [sentence_with(80.0)] * 14)
        for crashes, told in ((0, "crashing is ahead of steady"), (1, "no clear difference between"), (4, "no clear difference between")):
            crashing = result_of("crashing", [sentence_with(None)] * crashes + [sentence_with(90.0)] * (14 - crashes))
            with self.subTest(crashes=crashes):
                found = voice_scores.table([crashing, steady])
                self.assertIn(told, found)
                self.assertEqual(f"crashing: {crashes} of 14 sentences lost" in found, crashes > 0)
                self.assertNotIn("steady: ", found)

    def test_a_sentence_every_voice_failed_on_is_not_shared(self):
        failed = {"sentence": "", "text": "", "error": "fell over", "parts": voice_rubric.failed_parts(True)}
        for count, is_ranked in ((4, True), (5, False)):
            one, other = (result_of(name, [failed] * count + [sentence_with(score)] * (14 - count)) for name, score in (("one", 90.0), ("other", 70.0)))
            found = voice_scores.table([one, other])
            with self.subTest(failed=count):
                self.assertIn(f"words: scored on the {14 - count} of 14 sentences", found)
                self.assertEqual("No ranking" not in found, is_ranked)

    def test_a_voice_alone_that_fails_shares_nothing_to_tell(self):
        failed = {"sentence": "", "text": "", "error": "fell over", "parts": voice_rubric.failed_parts(True)}
        found = voice_scores.table([result_of("alone", [failed] * 5 + [sentence_with()] * 9)])
        self.assertNotIn("sentences", found)

    def test_one_voice_alone_keeps_its_total(self):
        alone = result_of("alone", [sentence_with(80.0)] * 5 + [sentence_with(None)] * 9)
        self.assertEqual(last_row(voice_scores.table([alone])), "| all | 100 | 94 |")

    def test_nothing_is_said_about_sharing_when_all_is_shared(self):
        found = voice_scores.table([self.better, {**self.better, "voice": "same"}])
        self.assertNotIn("sentences", found)
        self.assertEqual(last_row(found), "| all | 100 | 94 | 94 |")


def measured(first=0.4, making=1.0, lasting=4.0, words=100.0):
    sentence = sentence_with(words, **{"first sound": first, "loudness": -20.0, "clipping": 0.0})
    return {**sentence, "making_seconds": making, "sound_seconds": lasting}


class TheMeasures(unittest.TestCase):
    def rows(self, *results):
        lines = [[cell.strip() for cell in line.strip("| ").split("|")] for line in voice_scores.measures(list(results)).splitlines()]
        return {line[0]: line[1:] for line in lines}

    def with_memory(self, name, sentences, memory=None):
        return {**result_of(name, sentences), "memory_mb": memory}

    def test_two_voices_stand_side_by_side_with_what_was_measured(self):
        slow = self.with_memory("slow", [measured(first=0.8, making=3.0, words=90.0), measured(first=0.6, making=1.0)], 300)
        fast = self.with_memory("fast", [measured(making=0.5), measured(making=0.5)], 120)
        self.assertEqual(self.rows(slow, fast), {
            "measured": ["slow", "fast"], "---": ["---", "---"],
            "time to the first sound": ["0.70 s", "0.40 s"],
            "time per second of speech": ["0.500 s", "0.125 s"],
            "words heard back right": ["95.0 %", "100.0 %"],
            "loudness": ["-20.0 dB", "-20.0 dB"],
            "clipped sound": ["0.000 %", "0.000 %"],
            "memory": ["300 MB", "120 MB"],
        })

    def test_a_long_sentence_counts_for_its_length(self):
        found = self.rows(self.with_memory("one", [measured(making=1.0, lasting=1.0), measured(making=1.0, lasting=9.0)]))
        self.assertEqual(found["time per second of speech"], ["0.200 s"])

    def test_only_sentences_that_every_voice_has_are_measured(self):
        failed = {**sentence_with(), "parts": voice_rubric.failed_parts(True), "making_seconds": None, "sound_seconds": None}
        one = self.with_memory("one", [measured(first=9.0), measured()])
        found = self.rows(one, self.with_memory("other", [failed, measured()]))
        self.assertEqual(found["time to the first sound (1 of 2 sentences)"], ["0.40 s", "0.40 s"])

    def test_what_was_not_measured_is_said(self):
        found = self.rows(self.with_memory("one", [measured(words=None)]))
        self.assertEqual((found["words heard back right"], found["memory"]), (["not measured"], ["not measured"]))

    def test_the_stand_in_is_never_measured_beside_a_real_voice(self):
        found = self.rows(self.with_memory("one", [measured()]), self.with_memory(voice_scores.STAND_IN, [measured()]))
        self.assertEqual(found["measured"], ["one"])


class TheMemory(unittest.TestCase):
    def memory_of(self, voice, sizes):
        with unittest.mock.patch.object(voice_scores, "resident_mb", side_effect=sizes):
            return voice_scores.memory_used(voice, 100.0)

    def test_the_memory_is_what_grew_until_the_longest_sentence_was_spoken(self):
        said = []
        voice = types.SimpleNamespace(wav=said.append)
        self.assertEqual(self.memory_of(voice, [350.4]), 250)
        self.assertEqual(" ".join(said), LONG_SENTENCE)

    def test_memory_that_cannot_be_read_is_not_measured(self):
        self.assertIsNone(voice_scores.memory_used(GOOD, None))
        self.assertIsNone(self.memory_of(GOOD, [None]))
        self.assertIsNone(self.memory_of(BrokenVoice(), [350.0]))
        with unittest.mock.patch.object(voice_scores, "OWN_MEMORY", Path("/nowhere/statm")):
            self.assertIsNone(voice_scores.resident_mb())

    @unittest.skipUnless(voice_scores.OWN_MEMORY.is_file(), "this system does not tell a program its memory")
    def test_a_block_of_memory_is_seen(self):
        before = voice_scores.resident_mb()
        block = b"x" * 50_000_000
        self.assertAlmostEqual(voice_scores.resident_mb() - before, 50, delta=5)
        self.assertEqual(len(block), 50_000_000)


class TheChance(unittest.TestCase):
    runs = 400
    most_false_alarms = 0.07
    without_pauses = range(7)

    def spoken_again(self, chance, spread, worse=0.0):
        sentences = []
        for number in range(14):
            found = {}
            for part in voice_rubric.PARTS:
                usual = 95 - 3 * number - (worse if part.name == "words" else 0)
                found[part.name] = min(100.0, max(0.0, spread(chance, usual)))
            sentences.append(sentence_with(**found | ({"pauses": None} if number in self.without_pauses else {})))
        return {"model": "ears", "results": [result_of("voice", sentences)]}

    def share_called_different(self, spread):
        chance = random.Random(7)
        called = 0
        for _ in range(self.runs):
            before, after = self.spoken_again(chance, spread), self.spoken_again(chance, spread)
            found = voice_scores.compare_text(before, after)
            called += "no clear difference" not in found or any(part.worse in found for part in voice_rubric.PARTS)
        return called / self.runs

    def test_the_same_voice_is_called_different_in_about_one_of_twenty_runs_at_most(self):
        spreads = {
            "even": lambda chance, usual: chance.gauss(usual, 12),
            "now and then a bad one": lambda chance, usual: 100.0 if chance.random() < 0.8 else chance.uniform(0, 60),
        }
        for name, spread in spreads.items():
            with self.subTest(spread=name):
                self.assertLessEqual(self.share_called_different(spread), self.most_false_alarms)

    def test_two_names_for_the_same_voice_are_rarely_ranked(self):
        chance = random.Random(8)
        ahead = 0
        for _ in range(self.runs):
            one, other = (self.spoken_again(chance, lambda chance, usual: chance.gauss(usual, 12))["results"][0] for _ in range(2))
            ahead += "no clear difference" not in voice_scores.table([one, {**other, "voice": "other"}])
        self.assertLessEqual(ahead / self.runs, self.most_false_alarms)

    def test_a_voice_that_is_really_worse_is_noticed(self):
        chance = random.Random(9)
        noticed = 0
        for _ in range(100):
            before, after = (self.spoken_again(chance, lambda chance, usual: chance.gauss(usual, 8), worse) for worse in (0, 30))
            noticed += voice_rubric.PARTS[0].worse in voice_scores.compare_text(before, after)
        self.assertGreaterEqual(noticed, 90)

    def test_failed_sentences_are_told_beside_the_average_of_the_others(self):
        failed = {"sentence": "", "text": "", "error": "fell over", "parts": voice_rubric.failed_parts(True)}
        whole, broken = (result_of("voice", [sentence_with()] * (14 - count) + [failed] * count) for count in (0, 8))
        found = voice_scores.compare_text({"model": "ears", "results": [whole]}, {"model": "ears", "results": [broken]})
        self.assertIn("100.0% of words before, 100.0% of words (8 failed) now", found)

    def test_a_comparison_says_how_many_sentences_were_shared(self):
        failed = {"sentence": "", "text": "", "error": "fell over", "parts": voice_rubric.failed_parts(True)}
        whole = result_of("voice", [sentence_with()] * 14)
        for other, told in ((whole, "on 14 of 14 sentences"), ({**whole, "sentences": whole["sentences"][:9]}, "on 9 of 14 sentences"),
                            (result_of("voice", [sentence_with(None)] * 3 + [sentence_with()] * 11), "on 14 of 14 sentences, words on 11"),
                            (result_of("voice", [failed] * 2 + [sentence_with()] * 12), "on 14 of 14 sentences")):
            for before, after in ((whole, other), (other, whole)):
                with self.subTest(told=told, first=before is whole):
                    first_line = voice_scores.compare_text({"model": "ears", "results": [before]}, {"model": "ears", "results": [after]}).splitlines()[0]
                    self.assertEqual(first_line.split(" of 100, ")[1].removesuffix(", no clear difference overall"), told)

    def test_a_part_is_told_from_three_points_on(self):
        for fall, is_told in ((2.9, False), (3.0, True)):
            with self.subTest(fall=fall):
                before, after = ({"model": "ears", "results": [result_of("voice", [sentence_with(score)] * 14)]} for score in (90.0, 90.0 - fall))
                self.assertEqual(voice_rubric.PARTS[0].worse in voice_scores.compare_text(before, after), is_told)

    def test_a_clearly_better_voice_is_ahead(self):
        better, worse = (result_of(name, [sentence_with(score)] * 14) for name, score in (("better", 90.0), ("worse", 70.0)))
        self.assertIn("better is ahead of worse", voice_scores.table([worse, better]))

    def test_the_output_says_what_clear_means(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as printed:
            path = Path(folder) / "a.json"
            path.write_text(json.dumps({"kind": "voices", **self.spoken_again(random.Random(1), lambda chance, usual: usual)}), encoding="utf-8")
            self.assertEqual(voice_scores.main(["compare", str(path), str(path)]), 0)
        self.assertIn("A difference is clear when", printed.getvalue())


class TheEqualLoudness(unittest.TestCase):
    def test_the_louder_one_comes_down_to_what_the_other_can_reach(self):
        even, peaky = sound_of(StandInVoice(volume=0.1)), sound_of(StandInVoice(volume=0.1))
        peaky.samples[len(peaky.samples) // 2] = 16000
        for sounds in ([even, peaky], [peaky, even]):
            matched, changes = voice_scores.equally_loud(sounds)
            one, other = map(voice_rubric.loudness, matched)
            self.assertAlmostEqual(one, other, delta=0.1)
            self.assertAlmostEqual(max(max(map(abs, sound.samples)) for sound in matched), voice_scores.HIGHEST_PEAK, delta=1)
            for sound, louder, change in zip(sounds, matched, changes):
                self.assertAlmostEqual(voice_rubric.loudness(louder) - voice_rubric.loudness(sound), change, delta=0.1)

    def test_sounds_that_still_differ_after_the_change_are_refused(self):
        half_faint = voice_rubric.Sound(array("h", ([16000, -16000] * 400 + [640, -640] * 400) * 10), 8000)
        with_a_click = voice_rubric.Sound(array("h", [400, -400] * 8000 + [32767] + [400, -400] * 8000), 8000)
        with self.assertRaisesRegex(ValueError, r"still \d\.\d dB apart"):
            voice_scores.equally_loud([half_faint, with_a_click])

    def test_sound_at_full_scale_comes_down_and_is_not_changed_in_place(self):
        full = voice_rubric.Sound(array("h", [32767, -32768] * 4000), 8000)
        matched, changes = voice_scores.equally_loud([full, sound_of(GOOD)])
        self.assertLess(changes[0], 0)
        self.assertLessEqual(max(abs(sample) for sound in matched for sample in sound.samples), voice_scores.HIGHEST_PEAK)
        self.assertEqual(full.samples[:2].tolist(), [32767, -32768])


class TheCommand(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sound_folder = self.folder / "sound"
        self.sound_folder.mkdir()
        self.enterContext(unittest.mock.patch.object(tempfile, "tempdir", str(self.sound_folder)))
        self.printed = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.voices = {}
        self.enterContext(unittest.mock.patch.object(voice_scores, "SENTENCES", FEW_SENTENCES))
        self.enterContext(unittest.mock.patch.object(voice_scores, "MORE_SENTENCES", {}))
        self.enterContext(unittest.mock.patch.object(voice_scores, "service_voice", self.service_voice))
        self.heard_files = []
        self.enterContext(unittest.mock.patch.object(voice_scores, "service_ears", lambda: voice_scores.Ears("made-up ears", self.hear)))

    def service_voice(self, model="", is_expressive=None):
        name = model or ("piper" if is_expressive else "piper-steady")
        if name not in self.voices:
            raise ModuleNotFoundError("No module named 'piper'")
        return self.voices[name]

    def hear(self, path):
        self.heard_files.append((path, path.is_file()))
        return list(voice_scores.SENTENCES.values())[int(path.stem) - 1]

    def run_voices(self, name, *more):
        return voice_scores.main(["run", "--out", str(self.folder / name), *more])

    def saved(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def test_two_voices_are_scored_side_by_side(self):
        self.voices = {"piper": GOOD, "piper-steady": StandInVoice(swing=0.0)}
        self.assertEqual(self.run_voices("a.json"), 0)
        self.assertIn("| part | of | piper | piper-steady |", self.printed.getvalue())
        self.assertIn("| words | 30 | 100 | 100 |", self.printed.getvalue())
        self.assertIn("| pitch | 5 | 100 | 0 |", self.printed.getvalue())
        self.assertNotIn("NOT RUN", self.printed.getvalue())

    def test_the_second_engine_is_measured_beside_todays(self):
        self.voices = {"piper": GOOD}
        with unittest.mock.patch.object(voice_scores, "installed_voice", lambda: StandInVoice(swing=0.0)), \
                unittest.mock.patch.object(voice_scores, "resident_mb", side_effect=[100.0, 180.0, 200.0, 350.0]):
            self.assertEqual(self.run_voices("a.json", "--engine", "piper", "--engine", "supertonic"), 0)
        self.assertIn("| memory | 80 MB | 150 MB |", self.printed.getvalue())
        self.assertIn("| measured | piper | supertonic |", self.printed.getvalue())
        self.assertIn("| words heard back right | 100.0 % | 100.0 % |", self.printed.getvalue())
        self.assertEqual([result["memory_mb"] for result in self.saved("a.json")["results"]], [80, 150])
        for result in self.saved("a.json")["results"]:
            for sentence in result["sentences"]:
                self.assertGreater(sentence["making_seconds"], 0)
                self.assertGreater(sentence["sound_seconds"], 0.5)

    def test_without_the_second_engine_one_sentence_says_so_and_todays_is_still_measured(self):
        self.voices = {"piper": GOOD}
        nowhere = self.folder / "none"
        with unittest.mock.patch.dict(sys.modules, {"sherpa_onnx": None}), unittest.mock.patch.dict("os.environ", {"SUPERTONIC_MODEL": str(nowhere)}):
            self.assertEqual(self.run_voices("a.json", "--engine", "piper", "--engine", "supertonic"), 1)
            self.assertEqual(voice_scores.main(["pairs", "piper", "supertonic"]), 1)
        said = f"NOT RUN: supertonic (missing: the package sherpa-onnx and the folder {nowhere}; docs/scores.md says how to get it)\n"
        self.assertEqual(self.printed.getvalue().count("supertonic"), 1)
        self.assertIn(said, self.printed.getvalue())
        self.assertEqual(self.errors.getvalue(), said)
        self.assertIn("| measured | piper |", self.printed.getvalue())

    def test_the_usual_run_does_not_ask_for_the_second_engine(self):
        self.voices = {"piper": GOOD, "piper-steady": GOOD}
        with unittest.mock.patch.object(voice_scores, "installed_voice", side_effect=AssertionError("the second engine was asked for")):
            self.assertEqual(self.run_voices("a.json"), 0)

    @unittest.mock.patch.object(voice_scores, "speak", side_effect=RuntimeError("not needed here"))
    def test_only_a_run_with_the_second_engine_speaks_the_further_sentences(self, _):
        self.voices = {"piper": GOOD}
        with unittest.mock.patch.object(voice_scores, "installed_voice", lambda: GOOD), \
                unittest.mock.patch.object(voice_scores, "MORE_SENTENCES", {"further": "One more."}):
            self.run_voices("a.json", "--engine", "piper")
            self.run_voices("b.json", "--engine", "piper", "--engine", "supertonic")
        spoken = [[[sentence["sentence"] for sentence in result["sentences"]] for result in self.saved(name)["results"]] for name in ("a.json", "b.json")]
        self.assertEqual(spoken, [[[*FEW_SENTENCES]], [[*FEW_SENTENCES, "further"]] * 2])

    def test_a_voice_speaks_once_before_it_is_measured(self):
        said = []
        voice = types.SimpleNamespace(wav=said.append)
        self.assertIs(voice_scores.ready_voice(lambda: voice), voice)
        self.assertEqual(said, [voice_scores.WARM_UP])

    def test_the_time_of_making_a_sentence_holds_every_piece(self):
        ticks = iter(range(100))
        pieces = len(voice_scores.spoken_chunks(LONG_SENTENCE))
        self.assertGreater(pieces, 1)
        with unittest.mock.patch.object(voice_scores.time, "perf_counter", lambda: next(ticks)):
            found = voice_scores.score_sentence(GOOD, None, LONG_SENTENCE, self.folder / "01.wav", lambda: 0.0)
        self.assertEqual((found["error"], found["making_seconds"]), ("", pieces))

    def test_a_voice_that_changes_its_sample_rate_halfway_fails_the_sentence(self):
        rates = iter((8000, 16000, 16000, 16000))
        voice = types.SimpleNamespace(wav=lambda text: StandInVoice(rate=next(rates)).wav(text))
        found = voice_scores.score_sentence(voice, None, LONG_SENTENCE, self.folder / "01.wav")
        self.assertEqual(found["error"], "ValueError: the voice changed its sample rate halfway")

    def test_every_piece_of_a_sentence_counts_in_the_time_of_making(self):
        ticks = iter(range(100))
        with unittest.mock.patch.object(voice_scores.time, "perf_counter", lambda: next(ticks)):
            voice = voice_scores.TimedVoice(GOOD)
            for piece in ("One.", "Two.", "Three."):
                voice.wav(piece)
        self.assertEqual(voice.seconds, 3)

    def test_the_sound_is_only_in_files_of_a_temporary_folder_that_goes_away(self):
        self.voices = {"piper": GOOD}
        with unittest.mock.patch("subprocess.Popen", side_effect=AssertionError("a program was started")):
            self.run_voices("a.json", "--engine", "piper")
        self.assertEqual(len(self.heard_files), len(voice_scores.SENTENCES))
        self.assertTrue(all(was_there and self.sound_folder in path.parents for path, was_there in self.heard_files))
        self.assertEqual(list(self.sound_folder.iterdir()), [])

    def test_a_voice_that_is_not_installed_is_named_and_a_stand_in_is_never_passed_off_as_it(self):
        self.assertEqual(self.run_voices("a.json"), 1)
        self.assertIn("NOT RUN: piper (ModuleNotFoundError", self.printed.getvalue())
        self.assertIn("says nothing about a real voice", self.printed.getvalue())
        self.assertIn("| words | 30 | not run |", self.printed.getvalue())
        self.assertEqual([result["voice"] for result in self.saved("a.json")["results"]], ["stand-in"])
        self.assertEqual(set(self.saved("a.json")["not_run"]), {"piper", "piper-steady"})

    def test_the_words_of_a_stand_in_are_never_scored_beside_a_real_voice(self):
        self.voices = {"piper": GOOD}
        self.assertEqual(self.run_voices("a.json", "--engine", "piper", "--engine", "stand-in"), 0)
        self.assertIn("| words | 30 | 100 | not run |", self.printed.getvalue())

    def test_a_missing_recogniser_leaves_the_words_out(self):
        self.voices = {"piper": GOOD}
        with unittest.mock.patch.object(voice_scores, "service_ears", side_effect=voice_scores.NotInstalled("no model")):
            self.assertEqual(self.run_voices("a.json", "--engine", "piper"), 1)
        self.assertIn("NOT RUN: speech recogniser (no model)", self.printed.getvalue())
        self.assertIn("| words | 30 | not run |", self.printed.getvalue())

    def test_a_voice_that_fails_or_says_nothing_scores_nothing(self):
        for voice, reason in ((BrokenVoice(), "the model fell over"), (SilentVoice(), "nothing can be heard"), (StereoVoice(), "16-bit mono")):
            with self.subTest(voice=type(voice).__name__):
                found = voice_scores.score_sentence(voice, voice_scores.Ears("made-up ears", self.hear), "Hello there.", self.folder / "01.wav")
                self.assertEqual({part["score"] for part in found["parts"].values()}, {0.0})
                self.assertIn(reason, found["error"])

    def test_a_recogniser_that_fails_is_told_and_costs_the_voice_nothing(self):
        def fail(path):
            raise RuntimeError("no text")

        found = voice_scores.score_sentence(GOOD, voice_scores.Ears("made-up ears", fail), "Hello there.", self.folder / "01.wav")
        self.assertIsNone(found["parts"]["words"]["score"])
        self.assertIn("the recogniser failed, RuntimeError: no text", found["error"])

    def test_only_the_first_chunk_is_waited_for(self):
        ticks = iter((10.0, 10.75))
        asked = []

        class Listed:
            def wav(self, text):
                asked.append(text)
                return GOOD.wav(text)

        _, making_seconds = voice_scores.speak(Listed(), LONG_SENTENCE, self.folder / "a.wav", lambda: next(ticks))
        self.assertEqual(making_seconds, 0.75)
        self.assertGreater(len(asked), 1)
        self.assertEqual(" ".join(asked), LONG_SENTENCE)

    @unittest.mock.patch.object(voice_scores, "SENTENCES", USUAL_SENTENCES)
    def test_a_new_run_says_in_plain_words_what_got_worse_since_the_last(self):
        self.voices = {"piper": GOOD}
        self.run_voices("voices-1.json", "--engine", "piper")
        self.assertNotIn("compared with", self.printed.getvalue())
        self.voices = {"piper": StandInVoice(comma_gap=0.03, stop_gap=0.03, lead=0.02, tail=0.02)}
        self.run_voices("voices-2.json", "--engine", "piper")
        self.assertIn("voices-1.json", self.printed.getvalue())
        self.assertRegex(self.printed.getvalue(), r"Fewer commas and full stops get a pause of a fitting length: \d+\.\d% of commas and full stops "
                                                  r"before, 0\.0% of commas and full stops now, most of all in: \w+")
        self.assertNotIn("More of the sound is clipped", self.printed.getvalue())

    def test_the_same_voice_twice_is_no_worse(self):
        self.voices = {"piper": GOOD}
        self.run_voices("voices-1.json", "--engine", "piper")
        self.run_voices("voices-2.json", "--engine", "piper")
        self.assertIn("no part got worse", self.printed.getvalue())

    @unittest.mock.patch.object(voice_scores, "SENTENCES", USUAL_SENTENCES)
    def test_every_part_that_got_worse_has_a_sentence(self):
        self.voices = {"piper": GOOD}
        self.run_voices("a.json", "--engine", "piper")
        before = self.saved("a.json")
        for part in voice_rubric.PARTS:
            after = json.loads(json.dumps(before))
            for sentence in after["results"][0]["sentences"]:
                if sentence["parts"][part.name]["score"] is not None:
                    sentence["parts"][part.name]["score"] = 40.0
            with self.subTest(part=part.name):
                found = voice_scores.compare_text(before, after).splitlines()
                self.assertEqual(len(found), 2)
                self.assertIn(part.worse, found[1])

    def test_different_recognisers_are_not_compared_on_words(self):
        self.voices = {"piper": GOOD}
        self.run_voices("a.json", "--engine", "piper")
        before, after = self.saved("a.json"), self.saved("a.json")
        after["model"] = "other ears"
        found = voice_scores.compare_text(before, after)
        self.assertIn("words are left out: heard by made-up ears before and other ears now", found)
        self.assertIn("without words", found)

    def test_a_sentence_that_changed_is_not_compared(self):
        self.voices = {"piper": GOOD}
        self.run_voices("a.json", "--engine", "piper")
        before, after = self.saved("a.json"), self.saved("a.json")
        for sentence in after["results"][0]["sentences"]:
            sentence["text"] += " More."
        self.assertIn("no sentence in common", voice_scores.compare_text(before, after))

    def test_an_older_result_file_is_never_written_over(self):
        (self.folder / "a.json").write_text("mine", encoding="utf-8")
        self.assertEqual(self.run_voices("a.json"), 2)
        self.assertEqual((self.folder / "a.json").read_text(encoding="utf-8"), "mine")

    def test_a_file_that_is_no_result_file_gets_one_plain_line(self):
        bad = self.folder / "bad.json"
        for text in ("", "[]", '{"kind": "tasks", "model": "m", "results": []}', '{"kind": "voices", "model": "m", "results": [1]}',
                     '{"kind": "voices", "model": "m", "results": [{"voice": "a", "sentences": [{}]}]}'):
            with self.subTest(text=text):
                bad.write_text(text, encoding="utf-8")
                self.errors.truncate(0)
                self.errors.seek(0)
                self.assertEqual(voice_scores.main(["compare", str(bad), str(bad)]), 2)
                self.assertEqual(len(self.errors.getvalue().strip().splitlines()), 1)
                self.assertIn("bad.json", self.errors.getvalue())

    def test_a_candidate_comes_from_a_file_or_a_model(self):
        candidate = self.folder / "candidate.py"
        candidate.write_text(f"import sys\nsys.path.insert(0, {str(HERE)!r})\nfrom voice_scores import StandInVoice\n\ndef low():\n    return StandInVoice(pitch=90.0)\n",
                             encoding="utf-8")
        self.voices = {"other.onnx": GOOD}
        voices, missing = voice_scores.started_voices([f"low={candidate}:low", "other=other.onnx"])
        self.assertEqual((voices["low"].pitch, voices["other"], missing), (90.0, GOOD, {}))

    def test_the_help_says_that_a_candidate_runs_as_you(self):
        for command in ("run", "pairs"):
            with self.subTest(command=command):
                self.printed.truncate(0)
                self.printed.seek(0)
                with self.assertRaises(SystemExit):
                    voice_scores.main([command, "--help"])
                self.assertIn("that file is run as you, so use only code you trust", " ".join(self.printed.getvalue().split()))

    def test_a_voice_that_is_not_understood_is_refused_in_one_line(self):
        for wanted in (["piper2"], ["=a.onnx"], ["a=b.py"], ["piper=other.onnx"], ["stand-in", "stand-in"]):
            with self.subTest(wanted=wanted):
                self.assertEqual(self.run_voices("a.json", *(word for one in wanted for word in ("--engine", one))), 2)

    def test_pairs_are_put_in_a_folder_without_telling_which_is_which(self):
        self.voices = {"piper": GOOD, "piper-steady": StandInVoice(swing=0.0)}
        folder = self.folder / "pairs"
        self.assertEqual(voice_scores.main(["pairs", "piper", "piper-steady", "--to", str(folder)]), 0)
        which = json.loads((folder / "which-is-which.json").read_text(encoding="utf-8"))
        self.assertEqual({path.name for path in folder.glob("*.wav")}, set(which))
        self.assertEqual(len(which), 2 * len(voice_scores.SENTENCES))
        self.assertFalse([name for name in which if "piper" in name])
        for number in range(1, len(voice_scores.SENTENCES) + 1):
            self.assertEqual({name for file, name in which.items() if file.startswith(f"{number:02d}-")}, {"piper", "piper-steady"})
        self.assertIn(voice_scores.FOR_YOUR_EARS[0], (folder / "sentences.txt").read_text(encoding="utf-8"))

    def test_pairs_are_in_chance_order(self):
        self.voices = {"piper": GOOD, "piper-steady": GOOD}
        folder = self.folder / "pairs"
        random.seed(1)
        voice_scores.main(["pairs", "piper", "piper-steady", "--to", str(folder)])
        which = json.loads((folder / "which-is-which.json").read_text(encoding="utf-8"))
        self.assertEqual({name for file, name in which.items() if file.endswith("-A.wav")}, {"piper", "piper-steady"})

    def test_pairs_leave_a_folder_with_files_alone(self):
        (self.folder / "mine.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(voice_scores.main(["pairs", "stand-in", "piper", "--to", str(self.folder)]), 2)

    def test_a_voice_that_fails_during_pairs_gets_one_line_and_leaves_no_folder(self):
        self.voices = {"piper": GOOD, "piper-steady": BrokenVoice()}
        folder = self.folder / "pairs"
        for more in (["--to", str(folder)], []):
            with self.subTest(more=more):
                self.errors.truncate(0)
                self.errors.seek(0)
                self.assertEqual(voice_scores.main(["pairs", "piper", "piper-steady", *more]), 2)
                self.assertEqual(self.errors.getvalue(),
                                 "piper-steady failed on 'number', so no pairs were made (RuntimeError: the model fell over)\n")
                self.assertFalse(folder.exists())
                self.assertEqual(list(self.sound_folder.iterdir()), [])

    def test_pairs_refuse_a_voice_that_cannot_be_heard(self):
        self.voices = {"piper": GOOD, "piper-steady": SilentVoice()}
        folder = self.folder / "pairs"
        self.assertEqual(voice_scores.main(["pairs", "piper", "piper-steady", "--to", str(folder)]), 2)
        self.assertEqual(self.errors.getvalue(), "piper-steady failed on 'number', so no pairs were made (NoSpeech: nothing can be heard)\n")
        self.assertFalse(folder.exists())

    def test_both_sounds_of_a_pair_are_equally_loud_and_the_text_says_what_was_changed(self):
        self.voices = {"piper": StandInVoice(volume=0.5), "piper-steady": StandInVoice(volume=0.05)}
        folder = self.folder / "pairs"
        self.assertEqual(voice_scores.main(["pairs", "piper", "piper-steady", "--to", str(folder)]), 0)
        which = json.loads((folder / "which-is-which.json").read_text(encoding="utf-8"))
        sentences, changes = (folder / "sentences.txt").read_text(encoding="utf-8").split(voice_scores.CHANGES_TITLE)
        self.assertNotIn(" dB", sentences)
        self.assertEqual(len(re.findall(r"^\d\d ", sentences, re.MULTILINE)), len(FEW_SENTENCES))
        told = dict(re.findall(r"^(\d\d A [-+]\d+\.\d dB, B [-+]\d+\.\d dB)()$", changes, re.MULTILINE))
        self.assertEqual(len(told), len(FEW_SENTENCES))
        for line in told:
            number, _, *changed = line.replace(",", "").split()
            changed = {"A": float(changed[0]), "B": float(changed[3])}
            sounds = {side: voice_rubric.read_sound(next(folder.glob(f"{number}-*-{side}.wav")).read_bytes()) for side in "AB"}
            by_voice = {which[next(folder.glob(f"{number}-*-{side}.wav")).name]: changed[side] for side in "AB"}
            with self.subTest(number=number):
                self.assertAlmostEqual(voice_rubric.loudness(sounds["A"]), voice_rubric.loudness(sounds["B"]), delta=0.1)
                self.assertAlmostEqual(by_voice["piper-steady"] - by_voice["piper"], 20, delta=0.3)
                self.assertEqual([voice_rubric.clipped_percent(sound) for sound in sounds.values()], [0.0, 0.0])

    def test_a_pair_that_cannot_be_made_equally_loud_is_refused(self):
        self.voices = {"piper": GOOD, "piper-steady": ClickingVoice()}
        folder = self.folder / "pairs"
        self.assertEqual(voice_scores.main(["pairs", "piper", "piper-steady", "--to", str(folder)]), 2)
        self.assertRegex(self.errors.getvalue(), r"^the two sounds of 'number' can't be made equally loud, so no pairs were made "
                                                 r"\(without clipping they only reach -46\.5 dB, less than -40 dB\)\n$")
        self.assertFalse(folder.exists())

    def test_a_run_measures_the_sound_as_the_voice_made_it(self):
        self.voices = {"piper": StandInVoice(volume=0.5), "piper-steady": StandInVoice(volume=0.05)}
        self.run_voices("a.json")
        loud, quiet = ([sentence["parts"]["loudness"]["value"] for sentence in result["sentences"]] for result in self.saved("a.json")["results"])
        for one, other in zip(loud, quiet):
            self.assertAlmostEqual(one - other, 20, delta=0.3)

    def test_pairs_need_both_voices(self):
        self.assertEqual(voice_scores.main(["pairs", "stand-in", "piper"]), 1)
        self.assertIn("NOT RUN: piper", self.errors.getvalue())


class TheSentences(unittest.TestCase):
    def test_a_good_voice_does_well_on_every_sentence(self):
        with tempfile.TemporaryDirectory() as folder:
            result = voice_scores.score_voice("good", GOOD, None, Path(folder), ALL_SENTENCES)
        self.assertEqual([sentence["sentence"] for sentence in result["sentences"]], list(ALL_SENTENCES))
        self.assertGreater(voice_rubric.total(voice_rubric.part_scores(result["sentences"])), 95)

    def test_the_second_engine_is_compared_on_thirty_and_every_other_run_keeps_its_fourteen(self):
        self.assertEqual(voice_scores.sentences_for(["piper", voice_scores.SECOND_ENGINE]), ALL_SENTENCES)
        self.assertEqual(len(ALL_SENTENCES), 30)
        self.assertEqual(len(set(ALL_SENTENCES.values())), 30)
        for wanted in (voice_scores.DEFAULT_ENGINES, ["piper", "new=/path/new.py:make_voice"]):
            self.assertEqual(voice_scores.sentences_for(wanted), USUAL_SENTENCES)

    def test_the_older_sentences_keep_every_word_so_older_results_can_be_compared(self):
        self.assertEqual(hashlib.sha256(json.dumps(USUAL_SENTENCES).encode()).hexdigest(), USUAL_SENTENCES_SHA256)
        self.assertEqual(list(USUAL_SENTENCES), ["number", "date", "time", "units", "money", "name", "address", "email", "list",
                                                             "question", "code word", "short", "bad news", "long"])


class TheRepository(unittest.TestCase):
    def test_saved_results_stay_out_of_the_repository(self):
        self.assertIn("tests/results/", (HERE.parent / ".gitignore").read_text(encoding="utf-8").splitlines())


class TheService(unittest.TestCase):
    def test_the_models_are_those_the_service_uses(self):
        service = (HERE.parent / "voice" / "assistant" / "arty_voice.py").read_text(encoding="utf-8")
        self.assertIn(f'"VOICE_MODEL", "{voice_scores.DEFAULT_VOICE_MODEL}"', service)
        self.assertIn(f'"COMMAND_MODEL", "{voice_scores.DEFAULT_COMMAND_MODEL}"', service)
        self.assertIn(f"self.senses.command_model, utterance, {voice_scores.COMMAND_BEAMS}, ", service)
        self.assertIn(f"NO_SPEECH_LIMIT = {voice_scores.NO_SPEECH_LIMIT}\n", service)


if __name__ == "__main__":
    unittest.main()
