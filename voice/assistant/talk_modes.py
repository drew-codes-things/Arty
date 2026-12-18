import re

WAKE = "wake"
PUSH_TO_TALK = "push_to_talk"
MUTED = "muted"
MODES = (WAKE, PUSH_TO_TALK, MUTED)
SPOKEN_WORD = re.compile(r"[a-z']+")
ADDRESS_WORDS = frozenset({"arty", "artie", "arti", "hey", "ok", "okay", "thanks", "thank", "you", "cheers", "please"})
EXIT_PHRASES = frozenset({
    "stop", "stop talking", "stop listening", "stop it", "that's all", "that is all", "that's it", "that will be all",
    "that'll be all", "never mind", "nevermind", "forget it", "goodbye", "bye", "bye bye", "be quiet", "quiet",
    "shush", "shh", "hush", "enough", "that's enough", "no more", "i'm done", "we're done", "all done"})


def core_words(text: str) -> list[str]:
    words = SPOKEN_WORD.findall(text.lower())
    while words and words[0] in ADDRESS_WORDS:
        words.pop(0)
    while words and words[-1] in ADDRESS_WORDS:
        words.pop()
    return words


def is_exit(text: str) -> bool:
    return " ".join(core_words(text)) in EXIT_PHRASES
