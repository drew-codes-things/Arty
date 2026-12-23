"""Faster first words: a chat answer's sentences go out while the model is still writing the rest.

Sent text can't be taken back (the desktop app may already have said it out loud), so a sentence goes
out only once it's complete and nothing will rewrite it, and Draft.finish makes the final answer start
with everything already sent. Clients can then treat the sent pieces as an ordinary append-only stream.
"""
import re
import threading

# The end of a sentence (or a line, for lists): where a piece of the answer can go out. Not a colon
# mid-line ('The error message "TypeError: ...'), which often isn't the end of anything.
SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+|\n+")
ROUND_BREAK = "\n\n"
FENCE = "```"
HELD_OBJECTS = (r"(?:that|it|this)(?: (?:for you|up|out|up for you|out for you))?|for you|into (?:that|it)|about (?:that|it)|"
                r"the (?:weather|forecast|file)|your (?:calendar|e-?mails?|inbox|servers?|lists?|reminders?)|"
                r"at (?:that|it|the file|your (?:lists?|reminders?))|back")
HOLDING_WORDS = re.compile(r"\s*(?:(?:(?:okay|ok|sure|right)[,.!]?\s+)?"
                           rf"(?:let me (?:just |quickly )?(?:check|look|see|think|find out|work)(?: (?:{HELD_OBJECTS}))?|"
                           rf"(?:i(?:'|\u2019)?m |i am )?(?:just )?(?:checking|looking|working)(?: (?:{HELD_OBJECTS}))?(?: for you)?(?: now)?|"
                           r"(?:one|just a) moment|just a (?:second|sec)|give me (?:just )?(?:one|a) (?:moment|second|sec)|hold on)"
                           r"(?: please|, please)?(?:\.{1,3}|!|\u2026)(?:\s+|\Z))+", re.IGNORECASE)

ONLY_A_START = re.compile(r"(?:(?:sure|okay|ok|right|of course|certainly|no problem)\b\W*)?"
                          r"(?:(?:i(?:'|\u2019)ll|i will|i(?:'|\u2019)m going to|i need to|let me|checking|looking|searching)\b.*|\W*)",
                          re.IGNORECASE | re.DOTALL)


def _in_code_block(text: str) -> bool:
    """Whether text ends inside an unclosed ``` block (sending it would turn the rest into code)."""
    return text.count(FENCE) % 2 == 1


def _join(before: str, after: str) -> str:
    return f"{before}{ROUND_BREAK}{after}" if before and after else before or after


def shared_length(sent: str, final: str) -> int:
    position = 0
    for char in sent:
        if char.isspace():
            continue
        while position < len(final) and final[position].isspace():
            position += 1
        if position >= len(final) or final[position] != char:
            return position
        position += 1
    return position


def shares_a_sentence(sent: str, final: str) -> bool:
    return bool(SENTENCE_END.search(final[:shared_length(sent, final)]))


def without_holding_words(text: str) -> str:
    return HOLDING_WORDS.sub("", text, count=1) if HOLDING_WORDS.match(text) else text


def holds_an_answer(text: str) -> bool:
    return any(not (HOLDING_WORDS.fullmatch(sentence) or ONLY_A_START.fullmatch(sentence)) for sentence in sentences_of(text))


def sentences_of(text: str) -> list[str]:
    return [sentence.strip() for sentence in SENTENCE_END.split(text) if sentence.strip()]


def without_sentences(text: str, unwanted: set[str]) -> str:
    kept, start = [], 0
    for separator in [*SENTENCE_END.finditer(text), None]:
        end, after = (separator.start(), separator.end()) if separator else (len(text), len(text))
        if text[start:end].strip() not in unwanted:
            kept.append(text[start:after])
        start = after
    return "".join(kept).strip()


def from_the_differing_sentence(sent: str, final: str) -> str:
    shared = shared_length(sent, final)
    sentence_starts = [found.end() for found in SENTENCE_END.finditer(final, 0, shared)]
    differing_start = sentence_starts[-1] if sentence_starts else 0
    rest = without_sentences(final[differing_start:], set(sentences_of(sent)))
    return f" {rest}" if rest else ""


def remainder(sent: str, final: str) -> str | None:
    """What `final` adds after `sent`, if it starts with it (whitespace may differ: trim_offers
    re-joins sentences with single spaces). None if it says something else."""
    if final.startswith(sent):
        return final[len(sent):]
    position = 0
    for char in sent:
        if char.isspace():
            continue
        while position < len(final) and final[position].isspace():
            position += 1
        if position >= len(final) or final[position] != char:
            return None
        position += 1
    return final[position:]


class Draft:
    """One chat turn's early text. The tool loop calls start_round before each model call and feed
    with each piece the model writes; the turn ends with finish(final answer)."""

    def __init__(self, on_text, tidy, is_offer):
        self.on_text = on_text    # gets each new piece of text, in order
        self.tidy = tidy          # the same per-sentence clean-up the final answer gets
        self.is_offer = is_offer  # "Let me know if..." sentences, which trim_offers may drop from the end
        self.earlier = ""         # sent during earlier model rounds of this turn
        self.sent = ""            # sent during this round
        self.raw = ""             # this round's text as the model wrote it
        self.used = 0             # how much of raw has gone out
        self.holds_back = False
        self.open = False
        self.holds_line = None
        self.said_first = ""
        self.heard_while_waiting: set[str] = set()
        self.lock = threading.RLock()

    def say_first(self, line: str) -> None:
        with self.lock:
            self.earlier = self.said_first = line
            self.on_text(line)

    def without_a_repeat(self, text: str) -> str:
        if not self.said_first and not self.heard_while_waiting:
            return text
        first = next((line for line in self.heard_while_waiting if text.startswith(line)), "")
        return without_holding_words(text.removeprefix(first).lstrip() if first else text)

    def is_writing(self) -> bool:
        return self.open and bool(self.raw[self.used:].strip())

    def everything(self) -> str:
        return _join(self.earlier, self.sent)

    def hold_back(self) -> None:
        self.holds_back = True

    def start_round(self, allowed: bool, holds_line=None):
        """A new model call. allowed=False holds this round back (its answer may be thrown away)."""
        with self.lock:
            self.earlier, self.sent, self.raw, self.used, self.open = self.everything(), "", "", 0, allowed and not self.holds_back
        self.holds_line = holds_line

    def feed(self, piece: str, risky):
        """More of the model's text. risky(text) says the round so far might yet be rewritten,
        which stops it going out for the rest of the round."""
        self.raw += piece
        if not self.open:
            return
        if risky(self.raw):
            self.open = False
            return
        start, ready = self.used, self.used
        for boundary in SENTENCE_END.finditer(self.raw, self.used):
            sentence = self.raw[start:boundary.start()].strip()
            if sentence and not self.is_offer(sentence) and not _in_code_block(self.raw[:boundary.start()]):
                ready = boundary.start()  # a held-back offer goes out once something follows it
            start = boundary.end()
        ready = max(self.used, min(ready, self.before_a_held_line()))
        if ready > self.used:
            self._send(self.raw[self.used:ready])
            self.used = ready

    def before_a_held_line(self) -> int:
        line_start = self.raw.rfind("\n") + 1
        if not self.holds_line or not self.holds_line(self.raw[line_start:]):
            return len(self.raw)
        return len(self.raw[:line_start].rstrip("\n"))

    def before_tools(self):
        """The round ended in tool calls, so its unfinished last sentence is complete: send it. Small models
        sometimes start writing the call as a ```json block first; an unclosed block like that is dropped."""
        end = self.raw.rindex(FENCE) if _in_code_block(self.raw) else len(self.raw)
        if self.open and end > self.used and self.raw[self.used:end].strip():
            self._send(self.raw[self.used:end].rstrip())
        self.used = max(self.used, len(self.raw))

    def _send(self, raw_piece: str):
        with self.lock:
            text = self.tidy(raw_piece)
            if self.sent:
                self.sent += text
                self.on_text(text)
                return
            text = self.without_a_repeat(text).lstrip()
            if text:
                self.sent = text
                self.on_text(ROUND_BREAK + text if self.earlier else text)

    def finish(self, final: str) -> str:
        """The answer to give, starting with exactly what was already sent."""
        final = self.without_a_repeat(final) or final
        if not self.sent:
            return _join(self.earlier, final)
        rest = remainder(self.sent, final)
        if rest is None and not shares_a_sentence(self.sent, final):
            return _join(self.everything(), final)
        if rest is None:
            rest = from_the_differing_sentence(self.sent, final)
        return _join(self.earlier, self.sent + rest)

    def show_the_rest(self, answer: str) -> None:
        with self.lock:
            shown = self.everything()
            if answer.startswith(shown) and len(answer) > len(shown):
                self.on_text(answer[len(shown):])
