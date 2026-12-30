import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server

WRITTEN = """Here is the plan (for *today*, not tomorrow) with [the map](https://example.com/map) at hand.

- first **pack** the bags and the maps
  - with the red one on top of all others
- then call a taxi for the four of us

1. Lock the door behind you, twice
2. Go

| Train | Time |
|---|---|
| Fast | 9:15 |

```python
def leave():
    return "now"
```

That is all."""
READ_ALOUD = [
    "Here is the plan for today, not tomorrow with the map at hand.",
    "first pack the bags and the maps with the red one on top of all others",
    "then call a taxi for the four of us 1. Lock the door behind you, twice",
    "2. Go Train Time --- --- Fast 9:15",
    "That is all.",
]
DELTA_SIZES = (1, 7, 5000)


def events_and_saved(monkeypatch, written, size=7, stop_after=None):
    saved = []

    def reply(user_text, note="", arty_started=False):
        for start in range(0, len(written), size):
            if stop_after is not None and start >= written.index(stop_after) + len(stop_after):
                arty_server.interrupt(arty_server.InterruptIn(chunks=2, share=0.0))
            yield written[start:start + size]

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(args))
    events = [json.loads(line) for line in arty_server._stream_reply("plan my day", speak=False)]
    return events, saved[0][1]


@pytest.mark.parametrize("size", DELTA_SIZES)
def test_the_chunks_carry_the_reply_exactly_as_it_was_written(monkeypatch, size):
    events, saved = events_and_saved(monkeypatch, WRITTEN, size)
    assert "".join(event["text"] for event in events if event["type"] == "chunk") == WRITTEN
    assert saved == WRITTEN
    assert events[-1]["reply"] == WRITTEN


def test_what_is_read_aloud_stays_as_it_was(monkeypatch):
    events, _ = events_and_saved(monkeypatch, WRITTEN)
    assert [event["speech"] for event in events if event["type"] == "chunk" and event["speech"]] == READ_ALOUD


def test_a_piece_with_nothing_to_show_comes_with_the_next_one(monkeypatch):
    written = "****************************\nAnd here are the words that follow the line of stars."
    events, _ = events_and_saved(monkeypatch, written)
    chunks = [event for event in events if event["type"] == "chunk"]
    assert [chunk["text"] for chunk in chunks] == [written]


def test_a_stopped_reply_keeps_the_lines_of_what_was_heard(monkeypatch):
    first = "- the first thing on the list is long enough to be read alone, without the next\n"
    second = "- the second thing on the list is also long enough to be read alone, as before\n"
    written = f"{first}{second}- the third is never reached, because the person has stopped it before that\nEnd."
    _, saved = events_and_saved(monkeypatch, written, stop_after="never reached")
    assert saved == f"{first}{second.rstrip()}..."


TOOLS_NOTE = "Tools you used or tried on their computer: opening notes.txt"
ORDINARY = [
    "Take it *unless* you are pregnant.",
    "This is *really* important, and so is *this* one.",
    "It *always* rains when I *considered* going out.",
    "Do **not** mix them, ***ever***.",
    "She *laughs* at everything he says.",
    "Radio *waves* travel at the speed of light.",
    "He was *considering his options* for a while.",
    "Dear [Name], thank you for your letter.",
    "Hi [First name] [Last name], your order [order number] is ready.",
    "[Your address]\n[Date]\n\nTo whom it may concern,",
    "Best regards,\n[Your name]",
    "Take arr[i] and swap it with arr[j + 1].",
    "Then grid[row][column] holds the value.",
    "Call it with *args and **kwargs in Python.",
    "Use `row[index]` and `items[-1]` here.",
    "The option `--force` is *dangerous*, so leave it out.",
    "Type `ls *.txt` to see them.",
    "- first **pack** the bags\n- then *call* a taxi",
    "* apples and pears\n* bread [wholemeal]\n* milk",
    "1. Preheat the oven\n2. Mix [dry] and *wet* parts\n3. Bake",
    "- [ ] Call the bank today\n- [ ] Buy milk and bread",
    "It was first seen in 1911 [1] and again in 1986 [2, 3].",
    "This is disputed.[^1]\n\n[^1]: See the later study.",
    "He said it [citation needed] more than once.",
    "The verdict [sic] stands, he wrote [emphasis added].",
    "The area is a*b*c and the rest is x * y.",
    "So f(x) = 2*x*y + 3, for x in [a, b].",
    "The set is {x | x > 0} and |x| is its size.",
    "The answer is [30], or 2 * 3 * 5.",
    "I would start with *Les Misérables* by Victor Hugo.",
    "*Waves* by Eduard von Keyserling is shorter than *The Waves*.",
    "*The Shining* scares people (considering its age) even now.",
    "Read *Smiles of a Summer Night* or [Stalker] next.",
    "## What it costs\n\nAbout *nine* pounds [per person].",
    "| Name | Use |\n|---|---|\n| *mint* | tea [cold] |",
    "Press [Enter], then *hold* [Shift] and click.",
    "The word *stretching* has two parts: *stretch* and *ing*.",
    "Pick [A], [B] or [C]; *none* of them is wrong.",
    "You (smiling people) and your file(s) are welcome.",
    "*Note that this star is never closed",
    "Translate *gracias* as [thank you], never as [please].",
    "**Dear [Name]**, the *final* date is [date].",
    "Light travels in *waves*.",
    "There are three kinds:\n- *waves*\n- *beams*\n- [pauses]",
    "| Kind | Size |\n|---|---|\n| *waves* | tall |",
    "*Waves* are tall, and *pauses* are short.",
    "*Smiles* of relief went round.",
    "I like the sun, *waves* and sand.",
    "He *smiles warmly*.",
    "Everyone *laughs*.",
    "Well *she laughs* at that.",
    "The crowd *waves back* at them.",
    "Yes, *stretches* of sand and *beams* of light.",
    "Read (thinks aloud) as a note.",
]
WITH_A_LINK = {
    "See [the smiling map](https://example.com/map) for *it*.": "See the smiling map for it",
    "[Waves](https://example.com/a) and [arr[0]](https://example.com/b) help.": "Waves and arr 0 help",
}
A_DIRECTION = {
    "*sighs* Fine, I will look at it.": "Fine, I will look at it.",
    "\\*sighs\\* Fine, I will look at it.": "Fine, I will look at it.",
    "Fine, I will look at it. *rolls her eyes*": "Fine, I will look at it.",
    "Fine (shrugs), I will look at it.": "Fine, I will look at it.",
    "[leans back] Fine, I will look at it.": "Fine, I will look at it.",
    "One thing first.\n\n*Tilts his head*\n\nThen the other thing.": "One thing first. Then the other thing.",
    "*smiles warmly* Fine, I will look at it.": "Fine, I will look at it.",
    "*waves* Hi there, good to see you.": "Hi there, good to see you.",
    "Hi there, good to see you! *waves*": "Hi there, good to see you!",
    "*waves* hi there, good to see you.": "hi there, good to see you.",
    "Well *sighs* fine, I will look at it.": "Well fine, I will look at it.",
    "Not again. Oh, *rolls her eyes* fine, I will look at it.": "Not again. Oh, fine, I will look at it.",
    "I guess *shrugs* we could look at it.": "I guess we could look at it.",
    "*laughs softly* That was a good one.": "That was a good one.",
    "*waves at you* That was a good one.": "That was a good one.",
    "*sighs deeply and leans back* That was a good one.": "That was a good one.",
    "That was a good one. (raises an eyebrow)": "That was a good one.",
    "Hey there *waves*": "Hey there",
    "*pauses* That was a good one.": "That was a good one.",
    "[looks away] That was a good one.": "That was a good one.",
    "*shakes head* That was a good one.": "That was a good one.",
}
WHOLE_SENTENCE_DIRECTIONS = [
    "leans back", "looks away", "waves at you", "pauses", "stretches", "stares at you", "glances over", "hums softly",
    "thinks quietly", "beams at you", "trails off", "looks down", "leans in", "waves goodbye", "glances away", "stares back",
    "leans forward", "looks up slowly", "hums along", "leans back and sighs",
]
SHORT_LIST_DIRECTIONS = [
    "smiles", "sighs", "laughs", "nods", "shrugs", "grins", "smirks", "chuckles", "giggles", "winks", "yawns", "gasps", "pouts",
    "frowns", "blushes", "groans", "blinks", "rolls her eyes", "tilts his head", "raises an eyebrow",
]
EMPHASIS_INSIDE = [
    "The price *looks off*.", "The numbers *look off*.", "The road *leans in*, then climbs.", "The colour *looks up close* like grey.",
    "His voice *trails off*.", "The sun *beams down*.", "The child *smiles*.", "My dog *yawns*, then sleeps.", "The audience *laughs*.",
    "When Anna *smiles*, the room lights up.", "If the cable *snaps*, stop.", "The price (*looks off*) again.", "The wall [leans back].",
    "The *price* *looks off*.", "Interest *trails off*.", "The gauge, *looks down*.", "*Looks off* to me.", "The offer *is not real*.",
    "Take *two* of them, not *three*.", "The colour is *grey*, the *favourite* color is *gray*.",
    "Das ist *wirklich* gut.", "C'est *très* important.", "Es *muy* tarde.",
]
AS_WRITTEN = [
    *ORDINARY, *WITH_A_LINK, *A_DIRECTION,
    "[stage directions] Fine, I will look at it.",
    "```python\nrow[index] = *waves*\n```\nThat is all of it.",
    "~~~\nrow[index] = 1. And so on, and so on, until the end of it all comes near.\nrow[other] = 2\n~~~\nThat is all of it.",
    "> [Your name] waves at you, *smiles*.\n> Bye.",
    "And that is all there is to say about it.\n\n***",
    "*waves*",
    "\u200eThe fam\u00adily \U0001f468\u200d\U0001f469\u200d\U0001f467 is\u200b here,\u2060 all of it.\ufeff",
    "The tools you used or tried on their computer: a saw [new] and a file [old].",
    "[Tools you used or tried] Fine, I will look at it.",
    "[Tools you used or tried on their computer\nare in the box] Fine, I will look at it.",
    "It said <context> and [Tools], no more than that.",
]
TOLD_NOTE = "For your reply above, you used or tried these tools on their computer: "
WITH_AN_ECHOED_NOTE = {
    f"[{TOOLS_NOTE}] Fine, I will [really] look at it.": "Fine, I will [really] look at it.",
    f"Fine, I will look at it [soon].\n\n[{TOOLS_NOTE}]": "Fine, I will look at it [soon].",
    f"Fine, I will [{TOOLS_NOTE}] look at it.": "Fine, I will look at it.",
    f"[ {TOOLS_NOTE}, then a[0] and b[1]. And more; {'reading a page. ' * 30}] Fine, [Name], it is.": "Fine, [Name], it is.",
    "It is open.\n\n[Tools you used or tried on their computer for that reply: opening youtube.com]\n\nEnjoy [it].": "It is open.\n\n\n\nEnjoy [it].",
    f"<context>{TOLD_NOTE}opening a page. And notes.txt (a note for you, not something to repeat)</context>\nFine, [Name], it is.": "Fine, [Name], it is.",
    f"Fine, I will look at it.\n[{TOOLS_NOTE}": "Fine, I will look at it.",
    f"[{TOOLS_NOTE}]": "",
}
MARKS_GONE = {"file(s)": "files"}


def words(text):
    for marked, plain in MARKS_GONE.items():
        text = text.replace(marked, plain)
    return re.findall(r"[^\W_]+", text)


@pytest.mark.parametrize("size", DELTA_SIZES)
@pytest.mark.parametrize("written", WITH_AN_ECHOED_NOTE)
def test_an_echoed_note_about_tools_and_nothing_else_is_taken_out(monkeypatch, written, size):
    events, saved = events_and_saved(monkeypatch, written, size)
    assert "".join(event["text"] for event in events if event["type"] == "chunk").strip() == WITH_AN_ECHOED_NOTE[written]
    assert saved == WITH_AN_ECHOED_NOTE[written] == events[-1]["reply"]
    assert not {"tools", "context"} & {word.lower() for word in spoken_words(events)}
    assert spoken_words(events) == words(WITH_AN_ECHOED_NOTE[written])


def spoken_words(events):
    return words(" ".join(event["speech"] for event in events if event["type"] == "chunk"))


@pytest.mark.parametrize("size", DELTA_SIZES)
@pytest.mark.parametrize("written", AS_WRITTEN)
def test_the_window_and_the_saved_chat_hold_every_word_as_written(monkeypatch, written, size):
    events, saved = events_and_saved(monkeypatch, written, size)
    assert "".join(event["text"] for event in events if event["type"] == "chunk") == written
    assert saved == written == events[-1]["reply"]


@pytest.mark.parametrize("size", DELTA_SIZES)
@pytest.mark.parametrize("written", ORDINARY)
def test_the_voice_says_every_word_of_an_ordinary_reply(monkeypatch, written, size):
    assert len(ORDINARY) >= 40
    events, _ = events_and_saved(monkeypatch, written, size)
    assert spoken_words(events) == words(written)


@pytest.mark.parametrize("written", WITH_A_LINK)
def test_the_voice_says_the_words_of_a_link_without_its_address(monkeypatch, written):
    events, _ = events_and_saved(monkeypatch, written)
    assert spoken_words(events) == words(WITH_A_LINK[written])


@pytest.mark.parametrize("written", A_DIRECTION)
def test_the_voice_leaves_out_the_stage_directions_on_the_list(monkeypatch, written):
    events, _ = events_and_saved(monkeypatch, written)
    assert " ".join(event["speech"] for event in events if event["type"] == "chunk" and event["speech"]) == A_DIRECTION[written]


@pytest.mark.parametrize("before", ["", "It is late. ", "It is late.\n\n", "\"It is late.\" ", "It is late! \U0001f642 ", "*sighs* "])
@pytest.mark.parametrize("direction", WHOLE_SENTENCE_DIRECTIONS)
def test_the_voice_leaves_out_a_direction_that_is_a_whole_sentence(direction, before):
    assert len(WHOLE_SENTENCE_DIRECTIONS) >= 20
    expected = words(before.replace("*sighs*", ""))
    for after in ("", " Now to bed.", "\n\nNow to bed."):
        assert words(arty_server.split_reply(f"{before}*{direction}*{after}")["speech"]) == expected + words(after)


@pytest.mark.parametrize("direction", SHORT_LIST_DIRECTIONS)
def test_the_voice_leaves_out_the_directions_of_the_short_list_beside_a_sentence(direction):
    assert len(SHORT_LIST_DIRECTIONS) >= 20
    for written in (f"*{direction}* fine, it is late.", f"Well *{direction}* fine, it is late.", f"Fine *{direction}*, it is late.",
                    f"Fine, it is late *{direction}*"):
        assert words(arty_server.split_reply(written)["speech"].lower()) in (["fine", "it", "is", "late"], ["well", "fine", "it", "is", "late"])


@pytest.mark.parametrize("size", DELTA_SIZES)
@pytest.mark.parametrize("written", EMPHASIS_INSIDE)
def test_the_voice_says_emphasis_inside_a_sentence_without_its_stars(monkeypatch, written, size):
    assert len(EMPHASIS_INSIDE) >= 20
    events, _ = events_and_saved(monkeypatch, written, size)
    assert spoken_words(events) == words(written)
    assert not any("*" in event["speech"] for event in events if event["type"] == "chunk")


@pytest.mark.parametrize("trouble", [arty_server.brain.BrainError("gone"), KeyError("arguments")])
def test_a_reply_that_breaks_off_keeps_the_code_the_window_showed(monkeypatch, trouble):
    saved = []
    code = "```python\nrow[index] = 1\n```\n"

    def reply(user_text, note="", arty_started=False):
        yield f"{code}And then you run it like this. "
        yield f"{code}Then "
        raise trouble

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(args))
    events = [json.loads(line) for line in arty_server._stream_reply("show me", speak=False)]
    assert saved[0][1] == "".join(event["text"] for event in events if event["type"] == "chunk").strip()


def test_the_note_about_tools_is_not_read_aloud(monkeypatch):
    events, _ = events_and_saved(monkeypatch, f"[{TOOLS_NOTE}; {'reading a page; ' * 9}] Fine, I will look at it.")
    assert [event["speech"] for event in events if event["type"] == "chunk"] == ["Fine, I will look at it."]
