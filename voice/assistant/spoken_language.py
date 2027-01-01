import collections
import functools
import re
import unicodedata

MOSTLY = 0.5
MIN_WORD_SCORE = 2
SCRIPTS_REMEMBERED = 4096
MAYBE_NOT_LATIN = re.compile(r"[^\x00-\u024f]|[\u00aa\u00b5\u00ba]")
WORD = re.compile(r"[^\W\d_]+")
LATIN = "LATIN"
LATIN_WORDS = {
    "en": frozenset("the and is are you it to of that this with for what have not be my your we can will in on was were he "
                    "she they me but or from our us them their there here these those".split()),
    "fr": frozenset("je tu nous vous est sont les des une que qui pas avec dans mais très cette elle ils oui merci bonjour "
                    "suis êtes".split()),
    "es": frozenset("el los las una que por para con pero muy está están soy eres sí gracias hola del también porque "
                    "cuando yo".split()),
    "de": frozenset("ich du wir ihr der das den dem ein eine einen nicht und ist sind mit auf für aber auch sehr danke "
                    "bitte wie".split()),
    "it": frozenset("il lo gli che non per con sono è sei ciao grazie molto anche perché della degli".split()),
    "pt": frozenset("um uma que não por para com mas muito são você obrigado olá também dos das em".split()),
    "nl": frozenset("ik jij wij het een niet en maar ook zijn met voor dat deze dit hoe dank bedankt hallo".split()),
}
LANGUAGES_OF_WORD = {word: [language for language, listed in LATIN_WORDS.items() if word in listed] for word in frozenset().union(*LATIN_WORDS.values())}


@functools.lru_cache(maxsize=SCRIPTS_REMEMBERED)
def script_of(character: str) -> str:
    return unicodedata.name(character, "").split(" ", 1)[0]


def word_languages(text: str) -> frozenset:
    words = [word.casefold() for word in WORD.findall(text)]
    scores = collections.Counter(language for word in words for language in LANGUAGES_OF_WORD.get(word, ()))
    best = max(scores.values(), default=0)
    if best == 0:
        return frozenset()
    leaders = frozenset(language for language, score in scores.items() if score == best)
    if "en" in leaders:
        return leaders
    if best < MIN_WORD_SCORE or switches_to_english(words, leaders):
        return frozenset()
    return leaders


def switches_to_english(words: list[str], leaders: frozenset) -> bool:
    foreign = frozenset().union(*(LATIN_WORDS[language] for language in leaders))
    last_foreign = max(index for index, word in enumerate(words) if word in foreign)
    return any(word in LATIN_WORDS["en"] for word in words[last_foreign + 1:])


def is_in_another_script(text: str) -> bool:
    if not MAYBE_NOT_LATIN.search(text):
        return False
    letters = [character for character in text if character.isalpha()]
    foreign = sum(script_of(character) != LATIN for character in letters)
    return bool(letters) and foreign >= MOSTLY * len(letters)


def seems_english(text: str) -> bool:
    guessed = word_languages(text)
    return not is_in_another_script(text) and (not guessed or "en" in guessed)
