import threading
import time
from pathlib import Path

import numpy

from process import brain
from process import config as cfg
from process.asr_func.listen import wake_match
from process.asr_func.speaker_match import NOT_SURE, SAME
from process.asr_func.talk_modes import has_unknown_letters, is_a_stop_sound, is_nothing_but_an_exit
from process.asr_func.turn_models import SILERO_CONTEXT, SileroSpeech
from process.asr_func.turn_watch import pcm_of
from process.asr_func.voice_guard import NOT_TAUGHT, PrintFile, VoiceGuard
from process.asr_func.voice_model import MODEL_CARD, carded_voice_model, embedder
from process.asr_func.voice_teaching import Teaching

FOLDER = Path("models", "voice-id")
PRINT_NAME = "voice_print.json"
SAY_IT_AGAIN = "I'm not sure that's you. Say it again in a longer sentence, or use one of your devices."
ONLY_THE_TAUGHT_VOICE = "Sorry, I only follow the voice I was taught."
LEARNED = "Thank you, I know your voice now. You can switch the voice check on."
STOPPED_TEACHING = "I stopped the voice lesson. Nothing changed."
FORGOTTEN_MEANWHILE = "I stopped the voice lesson, because you asked me to forget your voice."
ANOTHER_LESSON = "I stopped this voice lesson, because another one was asked for."
COULD_NOT_SAVE = "Arty couldn't save that, so nothing changed."
SPOKEN_YES_IS_NO_PROOF = "(a spoken yes is no proof)"
TOLD_AGAIN_AFTER_SECONDS = 10 * 60
HELP_TALK_SECONDS = 5 * 60
HELP_TALK_MESSAGES = 6
SPEECH_STATE_SHAPE = (1, 1, 128)
ON, OFF, FORGET = "on", "off", "forget"
WISHES = (ON, OFF, FORGET)


class WhisperSpeech(SileroSpeech):

    def __init__(self, session):
        super().__init__(session)
        self.hidden = self.cell = numpy.zeros(SPEECH_STATE_SHAPE, dtype=numpy.float32)

    def _score(self, chunk):
        window = numpy.concatenate([self.context, chunk])[numpy.newaxis, :]
        output, self.hidden, self.cell = self.session.run(None, {"input": window, "h": self.hidden, "c": self.cell})
        self.context = window[0, -SILERO_CONTEXT:]
        return float(numpy.asarray(output).reshape(-1)[0])


def whisper_speech():
    from faster_whisper.vad import get_vad_model

    return WhisperSpeech(get_vad_model().session)


def model_folder():
    places = [root / FOLDER for root in (cfg.DATA_ROOT, cfg.models_root())]
    return next((place for place in places if (place / MODEL_CARD).is_file()), None)


def open_voice_model():
    try:
        folder = model_folder()
        return None if folder is None else carded_voice_model(folder, embedder, whisper_speech())
    except Exception as error:
        print(f"[listen] the sound model for the voice check could not be opened: {type(error).__name__}", flush=True)
        return None


class VoiceCheck:

    def __init__(self, open_model=open_voice_model, ask_for_help=brain.voice_help, print_path=None, clock=time.monotonic,
                 find_model=model_folder):
        self.open_model = open_model
        self.find_model = find_model
        self.open_lesson = None
        self.why_the_last_lesson_ended = FORGOTTEN_MEANWHILE
        self.ask_for_help = ask_for_help
        self.clock = clock
        self.lock = threading.Lock()
        self.guard = VoiceGuard(None, PrintFile(print_path or cfg.DATA_ROOT / PRINT_NAME))
        self.told_at = None
        self.help_talk = []
        self.helped_at = 0.0

    @property
    def is_on(self):
        return self.guard.is_on

    def reply_option(self):
        return {"extra_system": f"\n{SPOKEN_YES_IS_NO_PROOF}"} if self.is_on else {}

    def hears_a_stop(self, text, names, is_over_arty=False):
        request = wake_match(text, names)
        said = text if request is None else request
        is_misheard = is_over_arty and is_a_stop_sound(said) and not has_unknown_letters(said)
        return self.is_on and (is_nothing_but_an_exit(said) or is_misheard)

    def words_instead(self, audio, text):
        if not self.is_on:
            return None
        verdict = self._verdict(audio)
        if verdict == SAME:
            return None
        if help_text := self.help_for(text):
            return help_text
        if verdict == NOT_SURE:
            return self.guard.words_when_not_sure(SAY_IT_AGAIN)
        return ONLY_THE_TAUGHT_VOICE if self._may_tell() else ""

    def help_for(self, text):
        now = self.clock()
        if now - self.helped_at > HELP_TALK_SECONDS:
            self.help_talk = []
        asked = {"role": "user", "content": text}
        try:
            help_text = self.ask_for_help([*self.help_talk, asked])
        except brain.BrainError as error:
            print(f"[listen] couldn't ask the brain whether someone needs help: {type(error).__name__}", flush=True)
            return ""
        if help_text:
            self.helped_at = now
            self.help_talk = [*self.help_talk, asked, {"role": "assistant", "content": help_text}][-HELP_TALK_MESSAGES:]
        return help_text

    def state(self):
        with self.lock:
            if self.is_on:
                self._open()
            return {**self.guard.status(), **self._known_without_opening(), "folder": str(cfg.DATA_ROOT / FOLDER)}

    def _known_without_opening(self):
        if self.guard.model is not None or self.is_on or self.find_model() is None:
            return {}
        return {"available": True, "note": "" if self.guard.saved.taught else NOT_TAUGHT}

    def follow(self, wish):
        with self.lock:
            if wish == ON:
                self._open()
            if wish == FORGET:
                self.open_lesson, self.why_the_last_lesson_ended = None, FORGOTTEN_MEANWHILE
            try:
                note = self.guard.forget() if wish == FORGET else self.guard.switch(wish == ON)
            except OSError as error:
                print(f"[listen] couldn't change the taught voice: {type(error).__name__}", flush=True)
                note = COULD_NOT_SAVE
        state = self.state()
        return {**state, "note": note or state["note"]}

    def lesson(self):
        with self.lock:
            self._open()
            problem = self.guard.why_not_taught()
            self.why_the_last_lesson_ended = ANOTHER_LESSON
            self.open_lesson = None if problem else Teaching(self.guard.model, self.clock)
            return self.open_lesson, problem

    def is_teaching(self, lesson):
        return lesson is self.open_lesson

    def take(self, lesson, audio):
        with self.lock:
            return lesson.take(lesson.model.listen(pcm_of(audio))) if self.is_teaching(lesson) else self.why_the_last_lesson_ended

    def learn(self, lesson):
        with self.lock:
            if not self.is_teaching(lesson):
                return self.why_the_last_lesson_ended
            try:
                return self.guard.learn(lesson.samples) or LEARNED
            except OSError as error:
                print(f"[listen] couldn't save the taught voice: {type(error).__name__}", flush=True)
                return COULD_NOT_SAVE

    def _verdict(self, audio):
        with self.lock:
            self._open()
            return self.guard.verdict(pcm_of(audio))

    def _open(self):
        if self.guard.model is None:
            self.guard.model = self.open_model()

    def _may_tell(self):
        now = self.clock()
        if self.told_at is not None and now - self.told_at < TOLD_AGAIN_AFTER_SECONDS:
            return False
        self.told_at = now
        return True
