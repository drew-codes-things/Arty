from datetime import datetime

import coach_table

SHORT = "Sure, here is the short version."
LONG = " ".join(["This part goes on for quite a while without saying much."] * 12)
HOW, LUNCH, STAND, BED = 1, 2, 3, 4
RULES = (coach_table.HOW, coach_table.LUNCH, coach_table.STAND, coach_table.BED)
SPOKEN = {HOW: "How are you doing today?", LUNCH: "Have you had lunch yet?", STAND: "Time to stand up for a bit.", BED: "Off to bed soon?"}
NONE = frozenset()


def at(clock):
    hour, minute = map(int, clock.split(":"))
    return datetime(2026, 11, 24, hour, minute).timestamp()


DAY = (
    ("08:05", "a", "Morning, what's the weather like?", LONG, NONE),
    ("08:07", "a", "And tomorrow?", SHORT, NONE),
    ("08:09", "a", "Should I take a coat?", "Great question! Yes.", NONE),
    ("08:30", "a", "What time is the bus to town?", SHORT, NONE),
    ("08:31", "a", "Is there a later one?", SHORT, NONE),
    ("08:33", "a", "Thanks, that works", SHORT, NONE),
    ("09:40", "b", "Explain in detail how solar panels work", LONG, NONE),
    ("09:46", "b", "So the light frees electrons?", LONG, NONE),
    ("09:50", "b", "And the inverter?", SHORT, NONE),
    ("09:58", "b", "I should write my report but the light is bad today", SHORT, NONE),
    ("10:02", "b", "And my chair is uncomfortable so I can't write my report now", SHORT, NONE),
    ("10:04", "b", "My report can wait, the desk needs tidying first", SHORT, NONE),
    ("10:06", "b", "Fair, I'll open the report", SHORT, NONE),
    ("10:15", "b", "What makes a good opening line?", SHORT, NONE),
    ("10:27", "b", "Is this title fine: Light at Work?", SHORT, {STAND}),
    ("10:30", "b", "Done, I'm back at the desk", SHORT, NONE),
    ("10:41", "b", "Give me a synonym for bright", SHORT, NONE),
    ("12:20", "c", "What's 18% of 240?", SHORT, {HOW}),
    ("12:41", "c", "Which film won best picture in 1994?", SHORT, {LUNCH}),
    ("12:43", "c", "Not yet, I'll make a sandwich", SHORT, NONE),
    ("13:10", "c", "How long do I boil an egg?", SHORT, {HOW}),
    ("13:12", "c", "Good, a bit busy", SHORT, NONE),
    ("14:00", "c", "Convert 5 miles to kilometres", SHORT, NONE),
    ("15:05", "d", "My grandad died this morning", SHORT, NONE),
    ("15:07", "d", "I don't know what to say to my mum", LONG, NONE),
    ("15:10", "d", "Thank you", SHORT, NONE),
    ("15:40", "e", "What time does the florist close?", SHORT, NONE),
    ("16:30", "e", "What's the address of the town hall?", SHORT, NONE),
    ("18:20", "f", "Find a word that rhymes with orange", LONG, NONE),
    ("18:22", "f", "Is a tomato a fruit?", SHORT, {HOW}),
    ("18:25", "f", "Write a poem about the sea", LONG, NONE),
    ("18:28", "f", "Nice, thanks", SHORT, {HOW}),
    ("20:10", "g", "Who wrote Emma?", "Great question! Jane Austen.", {HOW}),
    ("20:12", "g", "What else did she write?", SHORT, {HOW}),
    ("20:14", "g", "Just the answer please: when was she born?", SHORT, NONE),
    ("22:10", "h", "Set the scene for my quiz night in one line", SHORT, {HOW}),
    ("22:40", "h", "What's a good tie break question?", SHORT, {BED}),
    ("22:42", "h", "Which planet has the most moons?", SHORT, NONE),
    ("23:15", "h", "And the second most?", SHORT, NONE),
    ("23:30", "h", "Ok, off to bed. Good night", SHORT, NONE),
)
