import http.client
import io
import json
import os
import socketserver
import sys
import threading
import time
import unittest
import unittest.mock
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_review_brain import Server  # noqa: E402

import speaking_voice  # noqa: E402

RATE = 22050
ONE_SECOND = b"\x01\x00" * RATE
ENGLISH = "I can help you with that today."
FRENCH = "Bonjour, je suis très content de vous voir."
RUSSIAN = "Привет, как у тебя дела сегодня?"
JAPANESE = "今日はとても良い天気ですね。"
TRICKLE_GAP_SECONDS = 0.05
TRICKLE_REPEATS = 20


def event(kind: str, data: dict | None = None, payload: bytes = b"") -> bytes:
    body = json.dumps(data).encode() if data else b""
    header = {"type": kind, "version": "1.0.0", "data_length": len(body), "payload_length": len(payload)}
    return json.dumps(header).encode() + b"\n" + body + payload


class FakeVoice(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, languages=("en",), audio=ONE_SECOND, error="", trickle=False, choices=(), breaks_at=None, knows_help=False):
        self.languages = list(languages)
        self.audio = audio
        self.error = error
        self.trickle = trickle
        self.choices, self.breaks_at, self.knows_help = choices, breaks_at, knows_help
        self.spoken: list[str] = []
        self.asked: list[dict] = []
        self.kinds: list[str] = []
        super().__init__(("127.0.0.1", 0), FakeVoiceHandler)


class FakeVoiceHandler(socketserver.StreamRequestHandler):
    def handle(self):
        header = json.loads(self.rfile.readline())
        data = json.loads(self.rfile.read(header["data_length"])) if header.get("data_length") else {}
        voice: FakeVoice = self.server
        voice.kinds.append(header["type"])
        if header["type"] == "describe":
            names = ["arty", *(f"arty-{choice}" for choice in voice.choices)]
            info = {"tts": [{"name": "voice", "voices": [{"name": name, "languages": voice.languages} for name in names]}]}
            self.wfile.write(event("info", info))
            return
        if header["type"] == "get-ready":
            return
        voice.spoken.append(data["text"])
        voice.asked.append(data)
        if voice.trickle:
            self.trickle_forever(event("audio-start", {"rate": RATE, "width": 2, "channels": 1}))
            return
        if voice.error:
            self.wfile.write(event("error", {"text": voice.error}))
            return
        audio_format = {"rate": RATE, "width": 2, "channels": 1}
        self.wfile.write(event("audio-start", audio_format))
        for start in range(0, len(voice.audio), len(ONE_SECOND)):
            self.wfile.write(event("audio-chunk", audio_format, voice.audio[start:start + len(ONE_SECOND)]))
        is_broken = voice.breaks_at is not None and len(voice.spoken) > voice.breaks_at
        says = {"name": "arty-piper"} if is_broken else data.get("voice")
        self.wfile.write(event("audio-stop", {"voice": says, "is_help": voice.knows_help} if voice.choices else None))

    def trickle_forever(self, data: bytes):
        for byte in data * TRICKLE_REPEATS:
            try:
                self.wfile.write(bytes([byte]))
                self.wfile.flush()
            except OSError:
                return
            time.sleep(TRICKLE_GAP_SECONDS)


def started(voice: FakeVoice, test: unittest.TestCase) -> FakeVoice:
    threading.Thread(target=voice.serve_forever, daemon=True).start()
    test.addCleanup(voice.server_close)
    test.addCleanup(voice.shutdown)
    host, port = voice.server_address
    patcher = unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: f"{host}:{port}"})
    patcher.start()
    test.addCleanup(patcher.stop)
    return voice


def fresh_limits(test: unittest.TestCase, most: int = speaking_voice.SENTENCES_PER_MINUTE) -> None:
    for name, value in (("pacing", speaking_voice.SentencePacing(most)), ("known_voices", speaking_voice.KnownVoices())):
        patcher = unittest.mock.patch.object(speaking_voice, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as reader:
        return reader.getnframes() / reader.getframerate()


class LanguageGuess(unittest.TestCase):
    def test_an_english_voice_speaks_english_and_unsure_text(self):
        for text in (ENGLISH, "Sounds great!", "42.", "OK, Robin."):
            self.assertTrue(speaking_voice.voice_speaks(text, ["en"]), text)

    def test_an_english_voice_does_not_speak_other_languages(self):
        for text in (FRENCH, "Ich bin heute sehr müde und das ist nicht gut.", RUSSIAN, JAPANESE, "안녕하세요, 반갑습니다."):
            self.assertFalse(speaking_voice.voice_speaks(text, ["en_GB"]), text)

    def test_a_voice_speaks_the_languages_it_lists(self):
        self.assertTrue(speaking_voice.voice_speaks(FRENCH, ["fr_FR"]))
        self.assertTrue(speaking_voice.voice_speaks(RUSSIAN, ["ru"]))
        self.assertTrue(speaking_voice.voice_speaks(JAPANESE, ["ja"]))
        self.assertFalse(speaking_voice.voice_speaks(ENGLISH, ["fr"]))

    def test_an_english_sentence_that_opens_with_a_foreign_phrase_is_spoken(self):
        for text in ("Gracias por todo, that was great.", "Merci beaucoup, je suis happy to help.",
                     "Danke, das ist nicht what I meant but it works."):
            self.assertTrue(speaking_voice.voice_speaks(text, ["en"]), text)

    def test_a_clearly_foreign_sentence_with_an_english_word_inside_is_still_refused(self):
        for text in ("Je pense que c'est une bonne idée, merci.", "Ich habe das Meeting nicht gesehen, danke."):
            self.assertFalse(speaking_voice.voice_speaks(text, ["en"]), text)

    def test_a_voice_that_lists_no_language_speaks_everything(self):
        self.assertTrue(speaking_voice.voice_speaks(FRENCH, []))


class Pacing(unittest.TestCase):
    def test_it_lets_a_set_number_through_each_minute(self):
        now = [0.0]
        pacing = speaking_voice.SentencePacing(2, 60.0, lambda: now[0])
        self.assertEqual([pacing.take(), pacing.take(), pacing.take()], [True, True, False])
        now[0] = 60.0
        self.assertTrue(pacing.take())


class SpeechRoute(Server):
    def setUp(self):
        super().setUp()
        fresh_limits(self)

    def speak(self, body, authorised=True):
        return self.request("POST", "/v1/speech", body=body, authorised=authorised)

    def test_an_owner_gets_one_sentence_as_wav_audio(self):
        voice = started(FakeVoice(), self)
        status, data = self.speak({"text": ENGLISH})
        self.assertEqual(status, 200)
        self.assertEqual(data[:4], b"RIFF")
        self.assertAlmostEqual(wav_seconds(data), 1.0, places=2)
        self.assertEqual(voice.spoken, [ENGLISH])

    def test_the_voice_gets_plain_words_and_nothing_is_left_out(self):
        voice = started(FakeVoice(), self)
        self.speak({"text": "It's **£3.50** at 14:30 (cash only)."})
        self.assertEqual(voice.spoken, ["It's 3 pounds 50 at two thirty pm (cash only)."])

    def test_it_answers_with_audio_headers(self):
        started(FakeVoice(), self)
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/speech", body=json.dumps({"text": ENGLISH}),
                           headers={"Authorization": f"Bearer {os.environ['BRAIN_API_KEY']}", "Content-Type": "application/json"})
        response = connection.getresponse()
        response.read()
        self.assertEqual(response.getheader("Content-Type"), "audio/wav")
        self.assertEqual(response.getheader("Cache-Control"), "private, no-store")

    def test_without_a_key_it_is_refused(self):
        voice = started(FakeVoice(), self)
        status, _ = self.speak({"text": ENGLISH}, authorised=False)
        self.assertEqual(status, 401)
        self.assertEqual(voice.spoken, [])

    def test_it_says_when_no_voice_is_set_up(self):
        with unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: ""}):
            status, body = self.speak({"text": ENGLISH})
        self.assertEqual(status, 501)
        self.assertIn(speaking_voice.NOT_SET_UP, body.decode())

    def test_another_language_is_refused_so_the_client_shows_captions(self):
        voice = started(FakeVoice(languages=["en"]), self)
        status, body = self.speak({"text": FRENCH})
        self.assertEqual(status, 422)
        self.assertIn(speaking_voice.OTHER_LANGUAGE, body.decode())
        self.assertEqual(voice.spoken, [])

    def test_a_voice_that_speaks_the_language_is_used(self):
        voice = started(FakeVoice(languages=["fr_FR"]), self)
        status, _ = self.speak({"text": FRENCH})
        self.assertEqual(status, 200)
        self.assertEqual(voice.spoken, [FRENCH])

    def test_empty_missing_and_long_text_is_refused(self):
        voice = started(FakeVoice(), self)
        long_text = "a" * (speaking_voice.MAX_SENTENCE_CHARS + 1)
        for body in ({"text": "   "}, {}, {"text": 5}, {"text": long_text}):
            self.assertEqual(self.speak(body)[0], 400, body)
        self.assertEqual(voice.spoken, [])

    def test_it_stops_at_the_sentence_limit(self):
        fresh_limits(self, most=2)
        started(FakeVoice(), self)
        statuses = [self.speak({"text": ENGLISH})[0] for _ in range(3)]
        self.assertEqual(statuses, [200, 200, 429])

    def test_a_voice_that_is_down_is_reported_without_details(self):
        voice = FakeVoice()
        host, port = voice.server_address
        voice.server_close()
        with unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: f"{host}:{port}"}), \
                self.assertLogs("brain", "WARNING"):
            status, body = self.speak({"text": ENGLISH})
        self.assertEqual(status, 502)
        self.assertEqual(json.loads(body)["error"]["message"], speaking_voice.NOT_ANSWERING)

    def test_a_voice_error_is_reported_as_not_answering(self):
        started(FakeVoice(error="broken"), self)
        with self.assertLogs("brain", "WARNING"):
            status, _ = self.speak({"text": ENGLISH})
        self.assertEqual(status, 502)

    def test_a_payload_outside_the_audio_is_refused(self):
        voice = speaking_voice.EventReader(io.BytesIO(event("audio-start", {"rate": RATE, "width": 2, "channels": 1}, b"xx")))
        with self.assertRaises(speaking_voice.VoiceError):
            voice.next(speaking_voice.MAX_AUDIO_BYTES)

    def test_a_voice_that_trickles_is_cut_off_at_the_call_deadline(self):
        started(FakeVoice(trickle=True), self)
        with unittest.mock.patch.object(speaking_voice, "FIRST_SOUND_SECONDS", 0.5), self.assertLogs("brain", "WARNING") as logged:
            began = time.monotonic()
            status, _ = self.speak({"text": ENGLISH})
            took = time.monotonic() - began
        self.assertEqual(status, 502)
        self.assertLess(took, 2.5)
        self.assertIn("took longer than", "\n".join(logged.output))

    def test_too_much_audio_for_one_sentence_is_refused(self):
        too_long = ONE_SECOND * (speaking_voice.MAX_AUDIO_BYTES // len(ONE_SECOND) + 2)
        started(FakeVoice(audio=too_long), self)
        with self.assertLogs("brain", "WARNING"):
            status, _ = self.speak({"text": ENGLISH})
        self.assertEqual(status, 502)


if __name__ == "__main__":
    unittest.main()
