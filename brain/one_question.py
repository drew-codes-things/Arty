import re

QUESTION = "Which {thing} do you mean: {options}?"
LAST_OPTION = " or "
OPTION_SEPARATOR = ", "
ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "last": -1}
PAIR_ORDINALS = {"former": 0, "latter": 1}
WORD = re.compile(r"[\w']+")
MOST_ANSWER_WORDS = 8
FILLER = frozenset({"the", "one", "please", "i", "i'm", "im", "mean", "meant", "to", "going", "it's", "its", "ok", "okay",
                    "thanks", "thank", "you", "yes", "yeah", "actually", "that", "go", "with", "let's", "lets", "pick",
                    "take", "choose", "i'll", "we", "we're", "a", "option", "in", "for", "me", "will", "be"})
DECLINES = re.compile(r"\?|\b(?:no|not|never|don't|dont|forget|cancel|neither|nor|none|nevermind|stop|skip|decide|later|"
                      r"unsure|maybe|either|whatever|anyway|instead|nothing|wait)\b|n't\b", re.I)


def listed(options: list[str]) -> str:
    if len(options) == 1:
        return options[0]
    return OPTION_SEPARATOR.join(options[:-1]) + LAST_OPTION + options[-1]


def ask(thing: str, options: list[str]) -> str:
    if len(options) < 2:
        raise ValueError(f"a question about the {thing} needs at least two options, got {options!r}")
    return QUESTION.format(thing=thing, options=listed(options))


def was_asked(text: str, thing: str, options: list[str]) -> bool:
    return len(options) >= 2 and (text or "").strip() == ask(thing, options)


def names(option: str, answer: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(option)}(?!\w)", answer, re.I))


def content_words(answer: str) -> list[str]:
    return [word for word in WORD.findall(answer.lower()) if word not in FILLER]


def is_a_clear_pick(answer: str) -> bool:
    return bool(answer.strip()) and not DECLINES.search(answer) and len(WORD.findall(answer)) <= MOST_ANSWER_WORDS


def picked_by_position(words: list[str], options: list[str]) -> str | None:
    if len(words) != 1:
        return None
    word = words[0]
    if word in ORDINALS:
        return options[ORDINALS[word] % len(options)]
    if len(options) == 2 and word in PAIR_ORDINALS:
        return options[PAIR_ORDINALS[word]]
    if word.isdigit() and 1 <= int(word) <= len(options):
        return options[int(word) - 1]
    return None


def chosen(answer: str, options: list[str]) -> str | None:
    if not options or not is_a_clear_pick(answer or ""):
        return None
    words = content_words(answer)
    named = [option for option in options if content_words(option) == words]
    if len(named) == 1:
        return named[0]
    return picked_by_position(words, options)
