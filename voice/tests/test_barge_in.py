import io
import logging
import os
import sys
import wave
from pathlib import Path

import numpy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
sys.path.insert(0, os.path.dirname(__file__))

from barge_in import (FRAME_BYTES, FRAME_SECONDS, NEW_SENTENCE_FRAMES, BargeInDetector, BargeInSettings,
                      barge_in_from_settings, resample, wav_to_reference)
from listening import WebrtcSpeech
from sim_audio import (FRAME, RATE, ambient, frames_of, level_db, load_phrase, scale_to_db, speaker_to_mic,
                       synthetic_speech, to_pcm)

PHRASES = os.environ.get("ARTY_TEST_PHRASES", "")
ECHO_DB = -28.0
LEAD_FRAMES = 0
HISS_DB = -45.0
HISSY_LEAD_IN_SECONDS = 0.8
LONG_BREATH_SECONDS = 1.5
SECOND_SENTENCE_AT = 3.04
HUM_DB = -42.0
ROOMS = {
    "near": dict(delay=0.08, reverb=0.2, distortion=0.0),
    "living": dict(delay=0.2, reverb=0.35, distortion=0.1),
    "big": dict(delay=0.35, reverb=0.5, distortion=0.25),
}


class Always:

    def __init__(self, answer):
        self.answer = answer

    def is_speech(self, frame):
        return self.answer


def wav_of(samples):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(to_pcm(samples))
    return buffer.getvalue()


def arty_reply(seed, seconds=7.0):
    return scale_to_db(synthetic_speech(seconds, seed), -20.0)


def drew_speech(seed=50, seconds=2.0, over_echo_db=0.0):
    return scale_to_db(synthetic_speech(seconds, seed), ECHO_DB + over_echo_db)


def run_reply(detector, room, reply_seed, drew=None, drew_at=3.0, burst=None, noise_seed=0, room_seed=0):
    reply = arty_reply(reply_seed)
    parameters = ROOMS[room]
    echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(room_seed), parameters["delay"],
                                      parameters["reverb"], 1.0, parameters["distortion"]), ECHO_DB)
    mic = echo + ambient(numpy.random.default_rng(noise_seed), len(echo))
    if drew is not None:
        start = int(drew_at * RATE)
        mic[start:start + len(drew)] += drew[:len(mic) - start]
    if burst is not None:
        start = int(drew_at * RATE)
        mic[start:start + len(burst)] += burst
    detector.reset_turn()
    detector.play(wav_of(reply))
    for index, frame in enumerate(frames_of(mic)):
        found = detector.feed(to_pcm(frame))
        if found:
            return (index + 1) * FRAME_SECONDS, found
    return None, None


def stops_by_answer(sentence_delays, seconds=3.0, answers=2, drew=None, drew_at=0.0, say=arty_reply, audio=None):
    near, detector, stops = ROOMS["near"], BargeInDetector(speech=WebrtcSpeech()), []
    sentences = [say(seed, seconds) for seed in range(len(sentence_delays))]
    starts = [index * int(seconds * RATE) + sum(sentence_delays[:index]) for index in range(len(sentence_delays))]
    mic = ambient(numpy.random.default_rng(0), starts[-1] + int((seconds + 1) * RATE))
    for start, delay, sentence in zip(starts, sentence_delays, sentences):
        rings_on = numpy.concatenate((sentence, numpy.zeros(RATE // 2)))
        echo = scale_to_db(speaker_to_mic(rings_on, numpy.random.default_rng(0), near["delay"], near["reverb"], 1.0), ECHO_DB)
        mic[start + delay:start + delay + len(echo)] += echo
    for answer in range(answers):
        detector.reset_turn()
        waiting = list(zip(starts, sentences))
        if drew is not None and answer == answers - 1:
            mic[int(drew_at * RATE):int(drew_at * RATE) + len(drew)] += drew
        for index, frame in enumerate(frames_of(mic)):
            if waiting and waiting[0][0] <= index * FRAME:
                detector.play(wav_of(waiting.pop(0)[1]))
            found = detector.feed(to_pcm(frame))
            if found:
                stops.append((answer, (index + 1) * FRAME_SECONDS))
                if audio is not None:
                    audio.append(found.audio)
                break
    return stops


def test_a_sentence_that_reaches_the_speakers_a_little_later_does_not_stop_arty():
    assert stops_by_answer([640, 960, 700, 900]) == []


@pytest.mark.parametrize("drew_at", [4.5, 7.7])
def test_someone_as_loud_as_the_echo_is_heard_in_a_later_sentence(drew_at):
    [(answer, stopped_at)] = stops_by_answer([640, 960, 700, 900], drew=drew_speech(), drew_at=drew_at)
    assert answer == 1
    assert drew_at < stopped_at < drew_at + 1.0


def hissy_recording(seed, seconds):
    lead_in = numpy.zeros(int(HISSY_LEAD_IN_SECONDS * RATE))
    voice = numpy.concatenate((lead_in, arty_reply(seed, seconds - HISSY_LEAD_IN_SECONDS)))
    return voice + scale_to_db(numpy.random.default_rng(seed).standard_normal(len(voice)), HISS_DB)


@pytest.mark.parametrize("sentence_delays", [[640, 960, 700, 900], [640, 2600, 700, 2200]])
def test_a_voice_with_hiss_before_its_first_word_does_not_stop_itself(sentence_delays):
    assert stops_by_answer(sentence_delays, answers=3, say=hissy_recording) == []


@pytest.mark.parametrize("into_the_sentence", [0.05, 0.3, 0.55])
def test_words_that_begin_as_a_sentence_begins_are_heard_soon_after(into_the_sentence):
    drew_at = SECOND_SENTENCE_AT + into_the_sentence
    [(answer, stopped_at)] = stops_by_answer([640, 960, 700, 900], drew=drew_speech(), drew_at=drew_at)
    assert answer == 1
    assert drew_at < stopped_at < SECOND_SENTENCE_AT + 1.1


def test_a_short_word_that_is_over_before_the_guard_is_still_heard_whole():
    word = drew_speech(seconds=0.4, over_echo_db=6.0)
    drew_at = SECOND_SENTENCE_AT + 0.1
    handed_over = []
    [(answer, stopped_at)] = stops_by_answer([640, 960, 700, 900], drew=word, drew_at=drew_at, audio=handed_over)
    assert answer == 1
    assert drew_at < stopped_at < SECOND_SENTENCE_AT + 1.1
    heard = numpy.frombuffer(handed_over[-1], dtype="<i2")
    assert len(heard) / RATE >= stopped_at - drew_at


@pytest.mark.parametrize("sentence_delays", [[640, 6400, 700, 5200], [900, 4000, 6000, 640]])
def test_a_sentence_that_starts_very_late_on_a_busy_computer_does_not_stop_arty(sentence_delays):
    assert stops_by_answer(sentence_delays, answers=3) == []
    [(answer, stopped_at)] = stops_by_answer(sentence_delays, drew=drew_speech(), drew_at=4.4)
    assert answer == 1
    assert 4.4 < stopped_at < 5.6


def words_with_pauses(over_echo_db=0.0):
    speech = drew_speech(over_echo_db=over_echo_db)
    is_a_word = numpy.arange(len(speech)) % int(0.25 * RATE) < int(0.15 * RATE)
    return speech * is_a_word


@pytest.mark.parametrize("drew_at", [4.4, 7.6])
def test_short_syllables_do_not_make_arty_take_the_speaker_for_its_echo(drew_at):
    [(answer, stopped_at)] = stops_by_answer([640, 960, 700, 900], drew=words_with_pauses(), drew_at=drew_at)
    assert answer == 1
    assert drew_at < stopped_at < drew_at + 1.2


def warmed_up(room, speech=None, settings=None):
    detector = BargeInDetector(settings, speech)
    for seed in (1, 2):
        run_reply(detector, room, seed)
    return detector


def test_her_own_voice_coming_back_through_the_mic_never_triggers_it():
    for room in ROOMS:
        detector = BargeInDetector()
        for seed in (1, 2, 3):
            at, _ = run_reply(detector, room, seed)
            assert at is None, (room, seed)


def test_talking_over_her_stops_her_within_a_fraction_of_a_second():
    for room in ROOMS:
        for over_echo_db in (0.0, -6.0):
            detector = warmed_up(room)
            speech = drew_speech(over_echo_db=over_echo_db)
            at, found = run_reply(detector, room, 4, speech, drew_at=3.0)
            assert at is not None, (room, over_echo_db)
            assert 3.0 <= at <= 3.0 + (0.5 if over_echo_db >= 0 else 0.8), (room, over_echo_db, at)
            assert found.audio


def test_a_short_knock_or_cough_does_not_stop_her():
    detector = warmed_up("living")
    burst = scale_to_db(numpy.random.default_rng(1).standard_normal(int(0.09 * RATE)), ECHO_DB + 10)
    at, _ = run_reply(detector, "living", 4, burst=burst)
    assert at is None


def test_nothing_triggers_before_she_has_been_talking_for_the_warm_up_time():
    settings = BargeInSettings(warmup_ms=1500)
    detector = warmed_up("near", settings=settings)
    early, _ = run_reply(detector, "near", 4, drew_speech(over_echo_db=12.0), drew_at=0.3)
    assert early is None or early >= 1.5


def test_without_any_reference_loud_sound_is_left_to_the_normal_listening_path():
    detector = BargeInDetector()
    loud = scale_to_db(synthetic_speech(3.0, 9), -20.0)
    for frame in frames_of(loud):
        assert detector.feed(to_pcm(frame)) is None
    assert detector.armed is False


@pytest.mark.parametrize("warmup_ms", [0, 10])
def test_without_a_warm_up_a_voice_is_still_left_alone_while_nothing_plays(warmup_ms):
    detector = BargeInDetector(BargeInSettings(warmup_ms=warmup_ms))
    quiet_then_loud = numpy.concatenate((ambient(numpy.random.default_rng(0), RATE), scale_to_db(synthetic_speech(3.0, 9), -20.0)))
    assert not any(detector.feed(to_pcm(frame)) for frame in frames_of(quiet_then_loud))
    assert detector.armed is False


def test_the_speech_check_can_veto_a_loud_noise():
    detector = warmed_up("near", speech=Always(False))
    at, _ = run_reply(detector, "near", 4, drew_speech(over_echo_db=12.0))
    assert at is None
    allowed = warmed_up("near", speech=Always(True))
    at, _ = run_reply(allowed, "near", 4, drew_speech(over_echo_db=12.0))
    assert at is not None


def test_the_audio_handed_over_starts_before_the_trigger_and_is_your_voice_not_her_echo():
    detector = warmed_up("living")
    speech = drew_speech(over_echo_db=0.0)
    at, found = run_reply(detector, "living", 4, speech, drew_at=3.0)
    frames_kept = len(found.audio) // FRAME_BYTES
    assert found.heard_frames == frames_kept
    assert FRAME_SECONDS * frames_kept <= BargeInSettings().preroll_ms / 1000 + FRAME_SECONDS
    pcm = numpy.frombuffer(found.audio, dtype="<i2").astype(numpy.float64) / 32768.0
    assert level_db(pcm[-FRAME * 3:]) > ECHO_DB - 8


def test_a_trigger_ends_the_turn_so_the_same_speech_does_not_fire_twice():
    detector = warmed_up("near")
    _, found = run_reply(detector, "near", 4, drew_speech(over_echo_db=6.0))
    assert found is not None
    assert detector.armed is False
    assert detector.feed(bytes(FRAME_BYTES)) is None


def test_reset_turn_drops_the_reference_still_waiting_to_be_played():
    detector = BargeInDetector()
    detector.play(wav_of(arty_reply(1)))
    detector.reset_turn()
    assert detector._pending.size == 0


def test_forgetting_the_room_throws_away_what_was_learned():
    detector = warmed_up("living")
    assert detector.canceller._weights.any()
    detector.forget_room()
    assert not detector.canceller._weights.any()
    assert detector.delay.lag is None


def test_a_long_gap_between_frames_clears_the_stale_reference():
    now = [0.0]
    detector = BargeInDetector(clock=lambda: now[0])
    detector.play(wav_of(arty_reply(1)))
    detector.feed(bytes(FRAME_BYTES))
    now[0] = 5.0
    detector.play(wav_of(arty_reply(2)[:RATE]))
    assert detector._pending.size == RATE


def test_audio_that_is_not_a_whole_number_of_frames_is_carried_over():
    detector = BargeInDetector()
    assert detector.feed(bytes(FRAME_BYTES // 2)) is None
    assert len(detector._pcm_rest) == FRAME_BYTES // 2
    assert detector.feed(bytes(FRAME_BYTES // 2 + 4)) is None
    assert len(detector._pcm_rest) == 4


def test_speech_in_another_sample_rate_is_resampled_to_16k_for_the_reference():
    tone = numpy.sin(2 * numpy.pi * 440 * numpy.arange(22050) / 22050)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(22050)
        writer.writeframes((tone * 16000).astype("<i2").tobytes())
    reference = wav_to_reference(buffer.getvalue())
    assert abs(len(reference) - RATE) <= 1
    assert abs(level_db(reference) - level_db(tone * 16000 / 32768)) < 0.5
    assert len(resample(numpy.zeros(0), 22050)) == 0


def test_stereo_speech_is_mixed_down_and_other_widths_are_refused():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(numpy.tile(numpy.array([1000, -1000], dtype="<i2"), 100).tobytes())
    assert numpy.allclose(wav_to_reference(buffer.getvalue()), 0)
    eight = io.BytesIO()
    with wave.open(eight, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(1)
        writer.setframerate(RATE)
        writer.writeframes(bytes(100))
    with pytest.raises(ValueError, match="16-bit"):
        wav_to_reference(eight.getvalue())


def test_speech_that_is_not_a_wav_is_logged_and_left_out_of_the_reference(caplog):
    detector = BargeInDetector()
    with caplog.at_level(logging.WARNING, logger="arty-voice"):
        detector.play(b"not a wav at all")
    assert detector._pending.size == 0
    assert "barge-in stays off" in caplog.text


def test_unreasonable_settings_are_refused():
    for bad in (dict(margin_db=0), dict(speech_ms=10), dict(warmup_ms=-1)):
        with pytest.raises(ValueError):
            BargeInSettings(**bad)


def test_barge_in_is_on_by_default_and_can_be_switched_off_or_tuned_from_the_environment():
    assert isinstance(barge_in_from_settings({}), BargeInDetector)
    assert barge_in_from_settings({"VOICE_BARGE_IN": " OFF "}) is None
    tuned = barge_in_from_settings({"VOICE_BARGE_MARGIN_DB": "12", "VOICE_BARGE_SPEECH_MS": "240",
                                    "VOICE_BARGE_WARMUP_MS": "900"})
    assert (tuned.settings.margin_db, tuned.settings.speech_ms, tuned.settings.warmup_ms) == (12.0, 240, 900)


def test_a_mistyped_barge_in_setting_names_the_setting():
    with pytest.raises(ValueError, match="VOICE_BARGE_IN must be on or off"):
        barge_in_from_settings({"VOICE_BARGE_IN": "maybe"})
    with pytest.raises(ValueError, match="VOICE_BARGE_MARGIN_DB must be a number"):
        barge_in_from_settings({"VOICE_BARGE_MARGIN_DB": "loud"})


def test_the_detector_keeps_up_with_real_time_by_a_wide_margin():
    import time
    detector = BargeInDetector()
    reply = arty_reply(1, 4.0)
    mic = reply * 0.1
    detector.play(wav_of(reply))
    started = time.perf_counter()
    count = 0
    for frame in frames_of(mic):
        detector.feed(to_pcm(frame))
        count += 1
    per_frame = (time.perf_counter() - started) / count
    assert per_frame < FRAME_SECONDS / 4


@pytest.mark.skipif(not PHRASES, reason="no recorded phrases (set ARTY_TEST_PHRASES)")
def test_with_recorded_phrases_her_echo_is_ignored_and_you_are_heard():
    folder = Path(PHRASES)
    reply = scale_to_db(numpy.concatenate([load_phrase(folder / f"{name}.wav") for name in ("dancing", "playlist", "spotify")]), -20.0)
    drew = scale_to_db(load_phrase(folder / "time.wav"), ECHO_DB)

    def play(detector, with_drew):
        echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(0), 0.2, 0.35, 1.0, 0.1), ECHO_DB)
        mic = echo + ambient(numpy.random.default_rng(1), len(echo))
        if with_drew:
            mic[int(3 * RATE):int(3 * RATE) + len(drew)] += drew
        detector.reset_turn()
        detector.play(wav_of(reply))
        for index, frame in enumerate(frames_of(mic)):
            if detector.feed(to_pcm(frame)):
                return (index + 1) * FRAME_SECONDS
        return None

    detector = BargeInDetector()
    assert play(detector, False) is None
    assert play(detector, False) is None
    at = play(detector, True)
    assert at is not None and 3.0 <= at <= 3.5


def test_the_first_reply_after_a_quiet_wait_does_not_stop_on_her_own_echo():
    for room in ROOMS:
        detector = BargeInDetector()
        for frame in frames_of(ambient(numpy.random.default_rng(1), int(2.5 * RATE))):
            assert detector.feed(to_pcm(frame)) is None
        at, _ = run_reply(detector, room, 1)
        assert at is None, room


def test_the_pause_after_a_barge_in_is_tunable_and_must_be_a_real_length():
    assert barge_in_from_settings({"VOICE_BARGE_PAUSE_MS": "600"}).pause_frames == 20
    assert barge_in_from_settings({}).pause_frames == 30
    with pytest.raises(ValueError):
        BargeInSettings(pause_ms=5)
    with pytest.raises(ValueError, match="VOICE_BARGE_PAUSE_MS must be a number"):
        barge_in_from_settings({"VOICE_BARGE_PAUSE_MS": "long"})


def answers_with_the_speaker_turned(detector, room, first_answer, change_db, turned_at=0.0, drew=None, drew_at=3.0):
    stops = []
    parameters, turned_from = ROOMS[room], int(turned_at * RATE)
    for answer in (first_answer, first_answer + 1):
        reply = arty_reply(answer)
        echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(0), parameters["delay"], parameters["reverb"], 1.0,
                                          parameters["distortion"]), ECHO_DB)
        echo[turned_from:] *= 10 ** (change_db / 20)
        mic = echo + ambient(numpy.random.default_rng(answer), len(echo))
        if drew is not None:
            start = int(drew_at * RATE)
            mic[start:start + len(drew)] += drew
        detector.reset_turn()
        detector.play(wav_of(reply))
        stops.append(next(((index + 1) * FRAME_SECONDS for index, frame in enumerate(frames_of(mic))
                           if detector.feed(to_pcm(frame))), None))
        turned_from = 0
    return stops


@pytest.mark.parametrize("turned_at", [0.0, 0.4, 3.0])
@pytest.mark.parametrize("change_db", [-12.0, -6.0, 4.0, 6.0, 12.0])
def test_turning_the_speaker_does_not_make_arty_stop_itself(change_db, turned_at):
    detector = warmed_up("near", speech=WebrtcSpeech())
    assert answers_with_the_speaker_turned(detector, "near", 4, change_db, turned_at) == [None, None]


@pytest.mark.parametrize("change_db", [-6.0, 6.0])
def test_someone_is_still_heard_in_the_answer_in_which_the_speaker_was_turned(change_db):
    detector = warmed_up("near", speech=WebrtcSpeech())
    drew = drew_speech(over_echo_db=change_db)
    stopped_at, _ = answers_with_the_speaker_turned(detector, "near", 4, change_db, drew=drew)
    assert stopped_at is not None and 3.0 < stopped_at < 4.0


def knows_the_room_after(playing_frames, floor_db=-60.0):
    detector = BargeInDetector()
    detector._knows_the_room = True
    detector._playing_frames = playing_frames
    detector._floor_window.extend([floor_db] * 40)
    return detector


def noise_at(level, seed):
    noise = numpy.random.default_rng(seed).standard_normal(FRAME)
    return noise * 10 ** ((level - level_db(noise)) / 20)


@pytest.mark.parametrize("playing_frames, below_the_echo_db, is_a_voice", [
    (NEW_SENTENCE_FRAMES - 1, 12.0, True), (NEW_SENTENCE_FRAMES - 1, 16.0, False),
    (NEW_SENTENCE_FRAMES, 16.0, True), (NEW_SENTENCE_FRAMES, 20.0, False)])
def test_what_is_left_far_below_the_expected_echo_is_no_voice(playing_frames, below_the_echo_db, is_a_voice):
    detector = knows_the_room_after(playing_frames)
    left = noise_at(-20.0 - below_the_echo_db, 1)
    detector._judge(noise_at(-20.0, 2) + left, left)
    assert (detector._score > 0) is is_a_voice


def test_quiet_between_two_sentences_does_not_lower_the_floor():
    quiet, speaking = knows_the_room_after(0), knows_the_room_after(1)
    for detector in (quiet, speaking):
        detector._judge(noise_at(-80.0, 1), noise_at(-80.0, 1))
    assert min(quiet._floor_window) == -60.0
    assert min(speaking._floor_window) == pytest.approx(-80.0, abs=0.5)


def test_the_old_floor_is_forgotten_when_the_echo_is_lost():
    detector = knows_the_room_after(100)
    detector._unjudged = True
    detector.feed(to_pcm(noise_at(-40.0, 1)))
    assert list(detector._floor_window) == [pytest.approx(-40.0, abs=0.5)]


def test_the_old_floor_is_forgotten_when_a_lost_echo_is_found(monkeypatch):
    detector = knows_the_room_after(100)

    def finds_the_echo(reference, mic, *_):
        detector.delay.lag = 3000
        return reference

    monkeypatch.setattr(detector.delay, "push", finds_the_echo)
    detector.feed(to_pcm(noise_at(-40.0, 1)))
    assert list(detector._floor_window) == [pytest.approx(-40.0, abs=0.5)]


@pytest.mark.parametrize("change, floor_db", [(2.0, -54.0), (0.5, -60.0)])
def test_a_new_level_lifts_the_floor_with_it_and_forgets_the_loud_frames_before_it(change, floor_db):
    detector = knows_the_room_after(100)
    detector._score = 5.0
    echo = noise_at(-20.0, 1)
    assert numpy.allclose(detector._at_the_new_level(change * echo, echo), 0.0)
    assert detector._score == 0.0
    assert list(detector._floor_window) == pytest.approx([floor_db] * 40, abs=0.1)


def humming(samples, seed, hum_db=HUM_DB):
    time, rng = numpy.arange(samples) / RATE, numpy.random.default_rng(seed)
    hum = sum(numpy.sin(2 * numpy.pi * 100 * tone * time + rng.uniform(0, 6)) / tone for tone in range(1, 7))
    return scale_to_db(hum, hum_db)


def answer_in_a_humming_room(detector, answer, drew=None, drew_at=3.0):
    reply = arty_reply(answer)
    echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(0), 0.08, 0.2, 1.0), ECHO_DB)
    mic = echo + ambient(numpy.random.default_rng(answer), len(echo)) + humming(len(echo), answer)
    if drew is not None:
        start = int(drew_at * RATE)
        mic[start:start + len(drew)] += drew
    detector.reset_turn()
    detector.play(wav_of(reply))
    return next(((index + 1) * FRAME_SECONDS for index, frame in enumerate(frames_of(mic)) if detector.feed(to_pcm(frame))), None)


def test_most_voices_softer_than_the_echo_are_heard_over_a_hum():
    detector = BargeInDetector(speech=WebrtcSpeech())
    assert [answer_in_a_humming_room(detector, answer) for answer in (1, 2)] == [None, None]
    stops = [answer_in_a_humming_room(detector, 4, drew_speech(voice, over_echo_db=-3.0)) for voice in range(50, 55)]
    assert sum(3.0 < (stopped_at or 0.0) < 4.0 for stopped_at in stops) >= 3


def test_forgetting_the_room_forgets_its_hum():
    detector = BargeInDetector()
    answer_in_a_humming_room(detector, 1)
    hum = humming(FRAME, 1)
    assert detector.steady.level_without_it(hum) < level_db(hum) - 20
    detector.forget_room()
    assert detector.steady.level_without_it(hum) == pytest.approx(level_db(hum))


def said_after_a_long_breath(seed, seconds):
    lead_in = numpy.zeros(int(LONG_BREATH_SECONDS * RATE))
    return numpy.concatenate((lead_in, arty_reply(seed, seconds - LONG_BREATH_SECONDS)))


def test_a_sentence_that_begins_with_a_long_breath_does_not_lose_the_room():
    detector = warmed_up("near", speech=WebrtcSpeech())
    reply = said_after_a_long_breath(4, 4.0)
    echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(0), 0.08, 0.2, 1.0), ECHO_DB)
    detector.reset_turn()
    detector.play(wav_of(reply))
    for frame in frames_of(echo + ambient(numpy.random.default_rng(1), len(echo))):
        assert detector.feed(to_pcm(frame)) is None
        assert detector.delay.lag is not None


def test_a_new_answer_does_not_judge_the_level_by_the_last_one():
    detector, echo = BargeInDetector(), noise_at(-20.0, 1)
    for _ in range(4):
        detector.level.change(echo, echo)
    detector.reset_turn()
    assert detector.level.change(2 * echo, echo) == pytest.approx(2.0)


def test_a_sentence_that_comes_later_and_softer_is_found_at_its_new_delay():
    detector = warmed_up("near", speech=WebrtcSpeech())
    known, moved_by = detector.delay.lag, 1600
    reply = arty_reply(4, 3.0)
    echo = scale_to_db(speaker_to_mic(reply, numpy.random.default_rng(0), 0.08, 0.2, 1.0), ECHO_DB - 9.0)
    mic = numpy.concatenate((numpy.zeros(moved_by), echo)) + ambient(numpy.random.default_rng(1), moved_by + len(echo))
    detector.reset_turn()
    detector.play(wav_of(reply))
    for frame in frames_of(mic[:RATE]):
        assert detector.feed(to_pcm(frame)) is None
    assert detector.delay.lag == pytest.approx(known + moved_by, abs=20)
