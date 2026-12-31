import time
from typing import Callable

from process.asr_func.single_words import words_of
from process.asr_func.speaker_match import Heard, fits_with, is_clear_enough, is_long_enough
from process.asr_func.voice_model import VoiceModel

SENTENCES = ("The kettle takes about three minutes to boil when it is full of cold water.",
             "I usually walk to the station along the river if the weather is dry.",
             "My favourite soup has carrots, lentils and a little bit of ginger in it.",
             "The garden gate squeaks loudly every time the wind blows from the west.",
             "On Thursday I have to call the dentist before I go out for lunch.")
FIRST = "Let's teach me your voice. Read each sentence after me, in your normal voice."
SAY = "Please say: {sentence}"
NOT_THAT_SENTENCE = "I didn't hear that sentence."
TOO_SHORT = "That was too short for me."
TOO_NOISY = "There was too much noise behind your voice."
ANOTHER_VOICE = "That sounded like someone else."
LONGEST_PAUSE_SECONDS = 120
MOST_TRIES = 15
SHARE_OF_WORDS = 0.6


def has_read(said: str, sentence: str) -> bool:
    wanted = words_of(sentence)
    return len(set(wanted) & set(words_of(said))) >= SHARE_OF_WORDS * len(set(wanted))


class Teaching:

    def __init__(self, model: VoiceModel, clock: Callable[[], float] = time.monotonic):
        self.model = model
        self.clock = clock
        self.samples: list[Heard] = []
        self.tries = 0
        self.has_begun = self.is_talked_over = self.begins_by_itself = False
        self.began_at = self.last_step = clock()

    @property
    def is_done(self) -> bool:
        return len(self.samples) == len(SENTENCES)

    @property
    def is_over(self) -> bool:
        return self.tries >= MOST_TRIES or self.clock() - self.last_step > LONGEST_PAUSE_SECONDS

    @property
    def sentence(self) -> str:
        return SENTENCES[len(self.samples)]

    def began_during(self, utterance: bytes) -> bool:
        was_talked_over, self.is_talked_over = self.is_talked_over, False
        speech_began = getattr(utterance, "speech_began", None)
        return was_talked_over if speech_began is None else speech_began < self.began_at

    def ask(self, before: str = "") -> list[str]:
        self.has_begun = True
        self.last_step = self.clock()
        return [*filter(None, [before]), SAY.format(sentence=self.sentence)]

    def take(self, heard: Heard) -> str:
        if not is_long_enough(heard, self.model.levels):
            return TOO_SHORT
        if not is_clear_enough(heard):
            return TOO_NOISY
        if self.samples and not fits_with(self.samples, heard, self.model.levels):
            return ANOTHER_VOICE
        self.samples.append(heard)
        return ""
